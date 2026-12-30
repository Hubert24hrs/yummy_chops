"""A shop runs out of something after it took an order (docs/adr/0046-sold-out-after-the-order.md). Pure rules: what each
answer makes of the order and of its price, and what goes back to the customer. Nothing is replaced without their yes."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from .allergens import TOLD, told_in
from .models import Order, OrderChange, PriceBreakdown, PricedLine, SettlementTerms
from .pricing import after_change
from .refunds import PARTS, Part, paid_parts, parts_of

#: `order.cancellation_reason` when the customer called it off because something was sold out.
SOLD_OUT = "item_sold_out"
#: What rounding can add up to over all changes of an order.
PARTS_OF_KOBO = 100
#: The most that the note of a line may hold (`CartLine.notes`).
NOTE = 200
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
    if offer:
        # With what the line says now: since the shop offered it, an allergy may have moved here from one that came off.
        lines[change.line] = offer.model_copy(update={"notes": line.notes})
        return lines
    return _still_told([*lines[: change.line], *lines[change.line + 1 :]], line)


def _still_told(lines: list[PricedLine], gone: PricedLine) -> list[PricedLine]:
    """What a customer is allergic to is written on one line of theirs only. When that one comes off, another one says it:
    the kitchen still cooks for them."""
    theirs = [i for i, line in enumerate(lines) if line.member_uid == gone.member_uid]
    told = {what for i in theirs for what in told_in(lines[i].notes)}
    missing = [
        what if "allerg" in what.lower() else f"{TOLD} {what}"  # words of their own say it already
        for what in told_in(gone.notes)
        if what not in told
    ]
    if not theirs or not missing:
        return lines
    notes = {i: " · ".join([*missing, *([lines[i].notes] if lines[i].notes else [])]) for i in theirs}
    at = next((i for i in theirs if len(notes[i]) <= NOTE), theirs[0])
    lines[at] = lines[at].model_copy(update={"notes": notes[at][:NOTE]})  # what is cut is not the allergy
    return lines


def without(
    order: Order, change: OrderChange, *, replaced: bool = False, most: int | None = None
) -> Smaller | None:
    """The order once this is decided: with what the shop offered (`replaced`), or without it. None: nothing is left.
    `most`: what the payment that covered it still has. Parts of a kobo from earlier changes can add up to one or two more:
    those stay with the order."""
    lines = _lines_after(order, change, change.replacement if replaced else None)
    if not any(line.line_total_kobo for line in lines):
        return None
    price = after_change(order.breakdown, order.settlement, lines)
    more = order.breakdown.total_kobo - price.breakdown.total_kobo - most if most is not None else 0
    if 0 < more <= PARTS_OF_KOBO:
        kept = {"service_fee_kobo": price.breakdown.service_fee_kobo + more}
        kept["total_kobo"] = price.breakdown.total_kobo + more
        price = price.model_copy(update={"breakdown": price.breakdown.model_copy(update=kept)})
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
    total = left.breakdown.total_kobo
    held = _without(order.stock_taken, [change]) or {}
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
        # Their bank took more back before: it says how much of the price is gone, and that is smaller now.
        **({"refund_total_kobo": total} if order.refund_total_kobo > total else {}),
    }


def ends_the_order(order: Order, change: OrderChange, *, by: By, now: datetime) -> dict[str, Any]:
    """The fields that change when the whole order is called off because of it."""
    ended = change.model_copy(update={"state": "order_cancelled", "answered_at": now, "answered_by": by})
    others = [c for c in order.changes if c.state == "waiting" and c.id != change.id]
    return _over(_put(order.changes, ended), now, _without(order.stock_taken, [change, *others]))


def called_off_while_asking(order: Order, now: datetime, held: Mapping[str, int] | None) -> dict[str, Any]:
    """The fields that change when the order ends for another reason while the customer is asked about something: nobody
    has to answer any more. `held`: what the order holds of the things the shop counts."""
    return _over(order.changes, now, _without(held, [c for c in order.changes if c.state == "waiting"]))


def _over(changes: Iterable[OrderChange], now: datetime, held: dict[str, int] | None) -> dict[str, Any]:
    changes = [
        c.model_copy(update={"state": "withdrawn", "answered_at": now}) if c.state == "waiting" else c
        for c in changes
    ]
    return {
        "changes": changes,
        "change_due_at": next_step(changes),
        **({} if held is None else {"stock_taken": held}),
    }


def _without(held: Mapping[str, int] | None, missing: Iterable[OrderChange]) -> dict[str, int] | None:
    """What an order holds of the things the shop counts, without what was not there: that never goes back to the count
    (services/stock.py)."""
    if held is None:
        return None
    left = dict(held)
    for change in missing:
        if change.item_id in left:
            left[change.item_id] = max(0, left[change.item_id] - change.quantity)
    return left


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
