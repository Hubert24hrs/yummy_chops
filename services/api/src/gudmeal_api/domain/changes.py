"""A shop runs out of something after it took an order (docs/adr/0046-sold-out-after-the-order.md). Pure rules: what each
answer makes of the order and of its price, and what goes back to the customer. Nothing is replaced without their yes."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from .models import Order, OrderChange, PriceBreakdown, PricedLine, SettlementTerms
from .pricing import after_change
from .refunds import PARTS, Part, paid_parts, parts_of

#: `order.cancellation_reason` when the customer called it off because something was sold out.
SOLD_OUT = "item_sold_out"
Answer = Literal["accept", "remove", "cancel_order"]
#: Who decided: the customer, what they chose at checkout, or nobody in time.
By = Literal["customer", "rule", "nobody"]


@dataclass(frozen=True)
class Smaller:
    """An order after something came off it, or something cheaper came in its place."""

    lines: list[PricedLine]
    breakdown: PriceBreakdown
    settlement: SettlementTerms
    refund_parts: dict[Part, int]  # what it costs less, by part (domain/refunds.py)

    @property
    def refund_kobo(self) -> int:
        return sum(self.refund_parts.values())


def find(order: Order, change_id: str) -> OrderChange | None:
    return next((c for c in order.changes if c.id == change_id), None)


def was_sold_out(order: Order) -> bool:
    """Something was, after the shop had taken the order. Not when the shop found it after all."""
    return any(c.answered_by != "shop" for c in order.changes)


def given_back(order: Order, member_uid: str) -> int:
    """What went back for things of this member of a group."""
    return sum(c.refund_kobo for c in order.changes if c.member_uid == member_uid)


def unit_price(line: PricedLine) -> int:
    return line.unit_price_kobo + line.options_unit_price_kobo


def _lines_after(order: Order, change: OrderChange, offer: PricedLine | None) -> list[PricedLine]:
    line = order.lines[change.line]
    left = line.quantity - change.quantity
    lines = list(order.lines)
    if left > 0:
        lines[change.line] = line.model_copy(
            update={"quantity": left, "line_total_kobo": unit_price(line) * left}
        )
        return [*lines, offer] if offer else lines  # at the end: the others keep their places
    lines[change.line : change.line + 1] = [offer] if offer else []
    return lines


def without(order: Order, change: OrderChange, *, replaced: bool = False) -> Smaller | None:
    """The order once this is decided: with what the shop offered (`replaced`), or without it. None: nothing is left."""
    lines = _lines_after(order, change, change.replacement if replaced else None)
    if not any(line.line_total_kobo for line in lines):
        return None
    price = after_change(order.breakdown, order.settlement, lines)
    before, now = paid_parts(order), parts_of(price.breakdown)
    return Smaller(
        lines=lines,
        breakdown=price.breakdown,
        settlement=price.settlement,
        refund_parts={part: before[part] - now[part] for part in PARTS if before[part] != now[part]},
    )


def decided(
    order: Order,
    change: OrderChange,
    left: Smaller,
    *,
    replaced: bool,
    by: By,
    now: datetime,
    taken: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """The fields of the order that change with the decision. `taken`: what it now holds of a counted thing that comes
    instead (services/stock.py)."""
    done = change.model_copy(
        update={
            "state": "accepted" if replaced else "removed",
            "answered_at": now,
            "answered_by": by,
            "refund_kobo": left.refund_kobo,
            "refund_parts": left.refund_parts,
        }
    )
    changes = _put(order.changes, done)
    if len(left.lines) < len(order.lines):  # a line is gone, and those behind it move up
        changes = [
            c.model_copy(update={"line": c.line - 1}) if c.state == "waiting" and c.line > change.line else c
            for c in changes
        ]
    held = _held(order, change)
    for item_id, number in (taken or {}).items():
        held[item_id] = held.get(item_id, 0) + number
    return {
        "lines": left.lines,
        "breakdown": left.breakdown,
        "settlement": left.settlement,
        "changes": changes,
        "change_due_at": next_step(changes),
        "updated_at": now,
        **({"stock_taken": held} if held or order.stock_taken is not None else {}),
    }


def ends_the_order(order: Order, change: OrderChange, *, by: By, now: datetime) -> dict[str, Any]:
    """The fields that change when the whole order is called off because of it."""
    ended = change.model_copy(update={"state": "order_cancelled", "answered_at": now, "answered_by": by})
    changes = closed(_put(order.changes, ended), now)
    return {
        "changes": changes,
        "change_due_at": next_step(changes),
        **({"stock_taken": _held(order, change)} if order.stock_taken is not None else {}),
    }


def _held(order: Order, change: OrderChange) -> dict[str, int]:
    """What the order holds of the things the shop counts, without what was not there: that never goes back to the
    count (services/stock.py)."""
    held = dict(order.stock_taken or {})
    if change.item_id in held:
        held[change.item_id] = max(0, held[change.item_id] - change.quantity)
    return held


def closed(changes: Iterable[OrderChange], now: datetime) -> list[OrderChange]:
    """The order ends for another reason: nobody has to answer any more."""
    return [
        c.model_copy(update={"state": "withdrawn", "answered_at": now}) if c.state == "waiting" else c
        for c in changes
    ]


def _put(changes: Iterable[OrderChange], change: OrderChange) -> list[OrderChange]:
    changes = list(changes)
    if any(c.id == change.id for c in changes):
        return [change if c.id == change.id else c for c in changes]
    return [*changes, change]


def owes(change: OrderChange) -> bool:
    """Money of it has to go back, and no refund is on record yet."""
    return change.refund_kobo > 0 and change.refund_id is None


def next_step(changes: Iterable[OrderChange]) -> datetime | None:
    """When something has to happen with one of them: the time to answer is over, or its refund has to be made."""
    times: list[datetime | None] = []
    for change in changes:
        if change.state == "waiting":
            times.append(change.answer_by)
        elif owes(change):
            times.append(change.answered_at)
    return min((at for at in times if at is not None), default=None)


def choices(order: Order, change: OrderChange) -> list[dict[str, Any]]:
    """What the customer can answer, and what goes back to them with it."""
    found: list[dict[str, Any]] = []
    if change.replacement is not None and (left := without(order, change, replaced=True)) is not None:
        found.append({"answer": "accept", "refund_kobo": left.refund_kobo})
    if (left := without(order, change)) is not None:
        found.append({"answer": "remove", "refund_kobo": left.refund_kobo})
    return [*found, {"answer": "cancel_order", "refund_kobo": order.breakdown.total_kobo}]
