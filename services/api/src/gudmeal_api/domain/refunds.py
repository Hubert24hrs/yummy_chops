"""What a customer gets back, and who bears it (ADR-0041). Pure rules in integer kobo: the reason and the order decide,
and the team may choose another amount.

What a customer paid has four parts: the food (after its discount), the delivery, the service fees, and the VAT that was
charged on the last two. A refund says how much of each part goes back, so that the books take it from where it went."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Literal, get_args

from pydantic import BaseModel, Field, field_validator

from ..errors import ValidationFailed
from .models import Order, PriceBreakdown, WaybillStage
from .money import allocate, apply_bps, format_naira
from .order_state import OrderStatus

Part = Literal["food", "delivery", "service", "vat"]
PARTS: tuple[Part, ...] = get_args(Part)
Liability = Literal["restaurant", "platform"]
Stage = Literal["before_completion", "after_completion"]
ReasonCode = Literal[
    "customer_cancelled",
    "cancelled_after_accept",
    "shop_rejected",
    "shop_timeout",
    "shop_cannot_fulfil",
    "no_rider",
    "cancelled_after_preparation",
    "not_delivered",
    "duplicate_payment",
    "late_payment",
    "payment_mismatch",
    "missing_item",
    "wrong_item",
    "quality",
    "damaged",
    "late_delivery",
    "chargeback",
    "item_removed",
    "other",
]
#: The team's words for a reason; the clients show these and have no list of their own.
IN_WORDS: dict[ReasonCode, str] = {
    "customer_cancelled": "Cancelled before the shop accepted",
    "cancelled_after_accept": "Cancelled after the shop accepted",
    "shop_rejected": "The shop could not take it",
    "shop_timeout": "The shop did not answer in time",
    "shop_cannot_fulfil": "The shop could not finish it",
    "no_rider": "No rider was found",
    "cancelled_after_preparation": "Cancelled after it was prepared",
    "not_delivered": "It never arrived",
    "duplicate_payment": "Paid twice",
    "late_payment": "Paid after it was cancelled",
    "payment_mismatch": "Another amount than was asked for",
    "missing_item": "Something was missing",
    "wrong_item": "The wrong thing came",
    "quality": "Bad or spoiled",
    "damaged": "Damaged on the way",
    "late_delivery": "It came very late",
    "chargeback": "The customer's bank took it back",
    "item_removed": "Something was sold out",
    "other": "Something else",
}
#: The same for a package: no shop accepts or prepares it.
OF_A_PACKAGE: dict[str, str] = {
    "customer_cancelled": "Cancelled before it was collected",
    "cancelled_after_preparation": "Cancelled when the rider had come for it",
}
#: How far a refund is, to go on from "this refund is already …", for our team.
SO_FAR: dict[str, str] = {
    "requested": "waiting for a decision",
    "approved": "approved",
    "processing": "with the payment provider",
    "needs_attention": "waiting for the customer's bank details",
    "failed": "approved, but it could not be made",
    "succeeded": "paid back",
    "rejected": "turned down",
    "called_off": "called off",
}
#: The order ends without ever being completed, or a payment has no order: the customer gets everything back.
ALL_BACK: frozenset[ReasonCode] = frozenset(
    {
        "customer_cancelled",
        "cancelled_after_accept",
        "shop_rejected",
        "shop_timeout",
        "shop_cannot_fulfil",
        "no_rider",
        "cancelled_after_preparation",
        "not_delivered",
        "duplicate_payment",
        "late_payment",
        "payment_mismatch",
    }
)
#: A payment of its own goes back, not what the order was paid with: it takes nothing from the order's parts.
OTHER_PAYMENT: frozenset[str] = frozenset({"duplicate_payment", "late_payment", "payment_mismatch"})
#: The order became smaller (domain/changes.py), and its price says so already: what is paid for it now is all that a
#: later refund can give back.
SMALLER_ORDER = "item_removed"
#: What the team can choose while an order is not completed, and afterwards.
WHILE_OPEN: tuple[ReasonCode, ...] = (
    "customer_cancelled",
    "cancelled_after_accept",
    "shop_cannot_fulfil",
    "no_rider",
    "cancelled_after_preparation",
    "not_delivered",
)
OPEN_PACKAGE: tuple[ReasonCode, ...] = (
    "customer_cancelled",
    "no_rider",
    "cancelled_after_preparation",
    "not_delivered",
)
AFTERWARDS: tuple[ReasonCode, ...] = (
    "missing_item",
    "wrong_item",
    "quality",
    "damaged",
    "late_delivery",
    "not_delivered",
    "other",
)
#: About single things of the order: the form asks which ones.
ABOUT_ITEMS: frozenset[ReasonCode] = frozenset({"missing_item", "wrong_item", "quality", "damaged"})
#: What a customer writes to us about, and the refund it usually leads to.
FROM_CATEGORY: dict[str, ReasonCode] = {
    "missing_item": "missing_item",
    "wrong_order": "wrong_item",
    "substitution": "wrong_item",
    "quality": "quality",
    "damaged": "damaged",
    "late_delivery": "late_delivery",
    "not_received": "not_delivered",
}


class RefundRule(BaseModel):
    """In percent of what was paid for a part. VAT goes back with the delivery and the fees that it was charged on."""

    food: int = Field(default=100, ge=0, le=100)
    delivery: int = Field(default=0, ge=0, le=100)
    fees: int = Field(default=0, ge=0, le=100)
    liability: Liability = "platform"
    # Nobody has to agree when the customer, the shop or the clock caused it. What the team asks for always waits for
    # finance.
    auto: bool = False
    # An order that ends early earns nobody anything. The share of their earning that a shop which cooked, and a rider who
    # came, get all the same: it was not their fault.
    pay_shop: int = Field(default=0, ge=0, le=100)
    pay_rider: int = Field(default=0, ge=0, le=100)


def _all(*, auto: bool = True, pay_shop: int = 0, pay_rider: int = 0) -> RefundRule:
    return RefundRule(food=100, delivery=100, fees=100, auto=auto, pay_shop=pay_shop, pay_rider=pay_rider)


def default_rules() -> dict[ReasonCode, RefundRule]:
    return {
        "customer_cancelled": _all(),
        "cancelled_after_accept": _all(),
        "shop_rejected": _all(),
        "shop_timeout": _all(),
        "shop_cannot_fulfil": _all(),
        "no_rider": _all(pay_shop=100),
        "cancelled_after_preparation": _all(auto=False, pay_shop=100, pay_rider=100),
        "not_delivered": _all(auto=False, pay_shop=100),
        "duplicate_payment": _all(),
        "late_payment": _all(),
        "payment_mismatch": _all(),
        "missing_item": RefundRule(liability="restaurant"),
        "wrong_item": RefundRule(liability="restaurant"),
        "quality": RefundRule(liability="restaurant"),
        "damaged": RefundRule(),
        "late_delivery": RefundRule(food=0, delivery=100),
        "chargeback": _all(auto=False),
        "other": RefundRule(),
    }


class RefundConfig(BaseModel):
    """The owner's refund rules, published with the prices. For something that was sold out there is no rule: what the
    order costs less goes back."""

    rules: dict[ReasonCode, RefundRule] = Field(default_factory=default_rules)

    @field_validator("rules")
    @classmethod
    def _complete(cls, given: dict[ReasonCode, RefundRule]) -> dict[ReasonCode, RefundRule]:
        """A document saved before a reason existed gets our rule for it."""
        return {**default_rules(), **given}


def check_refund_rules(cfg: RefundConfig) -> None:
    for code in sorted(ALL_BACK):
        rule = cfg.rules[code]
        if (rule.food, rule.delivery, rule.fees) != (100, 100, 100):
            raise ValidationFailed(
                f"“{IN_WORDS[code]}”: the customer gets everything back when an order never arrives",
                details={"field": f"refunds.rules.{code}"},
            )


# ---- the parts of an order ------------------------------------------------------------------------------------


def paid_parts(order: Order) -> dict[Part, int]:
    """What the customer paid, by part. The sum is the order's total."""
    return parts_of(order.breakdown)


def parts_of(b: PriceBreakdown) -> dict[Part, int]:
    food = max(0, b.subtotal_kobo - (b.discount_kobo - b.delivery_discount_kobo))
    service = b.service_fee_kobo + b.small_order_fee_kobo
    # Everything that moves it: the delivery, and for a waybill the ride to the hub and between the cities.
    return {
        "food": food,
        "delivery": b.total_kobo - food - service - b.vat_kobo,
        "service": service,
        "vat": b.vat_kobo,
    }


def line_values(order: Order) -> list[int]:
    """What was paid for each line: a discount on the food lowers all of them by their share."""
    totals = {str(i): line.line_total_kobo for i, line in enumerate(order.lines)}
    if not any(totals.values()):
        return list(totals.values())
    return list(allocate(totals, paid_parts(order)["food"]).values())


class RefundLine(BaseModel):
    line: int = Field(ge=0, le=500)  # its place in the order
    quantity: int = Field(ge=1, le=500)


class Taken(BaseModel):
    """What earlier refunds of the order gave back already, or will once they are decided."""

    parts: dict[Part, int] = Field(default_factory=dict)
    lines: dict[int, int] = Field(default_factory=dict)

    @property
    def amount_kobo(self) -> int:
        return sum(self.parts.values())


def taken_by(order: Order, refunds: Iterable[Mapping[str, Any]]) -> Taken:
    """`refunds`: rows with `amount_kobo`, `parts` and `lines`. One from before the parts were kept is spread as an amount
    typed by hand."""
    paid = paid_parts(order)
    parts = dict.fromkeys(PARTS, 0)
    lines: dict[int, int] = {}
    for row in refunds:
        given = row.get("parts")
        if given is None:
            given = spread(int(row["amount_kobo"]), {p: max(0, paid[p] - parts[p]) for p in PARTS})
        for part in PARTS:
            parts[part] += int(given.get(part) or 0)
        for each in row.get("lines") or ():
            lines[int(each["line"])] = lines.get(int(each["line"]), 0) + int(each["quantity"])
    return Taken(parts=parts, lines=lines)


def left_of(order: Order, taken: Taken) -> dict[Part, int]:
    """What can still go back, by part. All of it together is never more than what is left of the price: an order can
    become smaller after more of its food was paid back than there is in it now."""
    paid = paid_parts(order)
    left = {part: max(0, paid[part] - taken.parts.get(part, 0)) for part in PARTS}
    most = max(0, sum(paid.values()) - taken.amount_kobo)
    if sum(left.values()) <= most:
        return left
    fits = spread(most, left)
    return {part: fits.get(part, 0) for part in PARTS}


def spread(amount_kobo: int, left: Mapping[Part, int], first: Sequence[Part] = ()) -> dict[Part, int]:
    """An amount over the parts it is taken from, one after the other: `first`, then food, delivery, service and VAT.
    What does not fit (a payment of its own) is food."""
    parts: dict[Part, int] = {}
    rest = amount_kobo
    for part in dict.fromkeys((*first, *PARTS)):
        parts[part] = min(rest, max(0, left.get(part, 0)))
        rest -= parts[part]
    parts["food"] += rest
    return {part: parts[part] for part in PARTS if parts[part]}


# ---- what a refund should be ----------------------------------------------------------------------------------


class RefundPlan(BaseModel):
    reason_code: ReasonCode
    amount_kobo: int
    parts: dict[Part, int] = Field(default_factory=dict)
    lines: list[RefundLine] = Field(default_factory=list)
    liability: Liability
    auto: bool = False
    # Paid by Yummy Chops on top, once the refund is agreed to: the order itself earns them nothing any more.
    shop_kobo: int = 0
    rider_kobo: int = 0


def stage_of(order: Order) -> Stage:
    return "after_completion" if order.completed_at else "before_completion"


def _chosen(order: Order, lines: Sequence[RefundLine], taken: Taken) -> list[RefundLine]:
    """The things a refund is for: each one is in the order, and was not paid back already."""
    wanted: dict[int, int] = {}
    for each in lines:
        wanted[each.line] = wanted.get(each.line, 0) + each.quantity
    for at, quantity in wanted.items():
        if at >= len(order.lines):
            raise ValidationFailed("That is not in this order", details={"line": at})
        line = order.lines[at]
        left = line.quantity - taken.lines.get(at, 0)
        if quantity > left:
            raise ValidationFailed(
                f"{line.name} was refunded already"
                if left <= 0
                else f"Only {left} × {line.name} can still be refunded",
                details={"line": at, "left": max(0, left)},
            )
    return [RefundLine(line=at, quantity=quantity) for at, quantity in sorted(wanted.items())]


def _worth(order: Order, lines: Sequence[RefundLine]) -> int:
    values = line_values(order)
    return sum(
        (2 * values[each.line] * each.quantity + order.lines[each.line].quantity)
        // (2 * order.lines[each.line].quantity)
        for each in lines
    )


def _percent(amount_kobo: int, percent: int) -> int:
    return apply_bps(amount_kobo, percent * 100)


def bearer(order: Order, wanted: Liability) -> Liability:
    """Only a shop can bear a refund instead of us; a package has none."""
    return "platform" if order.is_parcel or order.is_waybill or order.is_leg else wanted


def reasons_for(order: Order) -> tuple[ReasonCode, ...]:
    """What our team can choose from now."""
    if order.completed_at is not None:
        return AFTERWARDS
    return OPEN_PACKAGE if order.is_parcel or order.is_waybill else WHILE_OPEN


def reason_label(code: str | None, order: Order | None = None) -> str | None:
    """A reason in our team's words, as they fit the order."""
    package = order is not None and (order.is_parcel or order.is_waybill)
    return (OF_A_PACKAGE.get(code or "") if package else None) or IN_WORDS.get(code or "")  # type: ignore[call-overload,no-any-return]


def propose(
    order: Order,
    reason_code: ReasonCode,
    rules: RefundConfig,
    *,
    taken: Taken | None = None,
    lines: Sequence[RefundLine] = (),
    liability: Liability | None = None,
) -> RefundPlan:
    """What the rules give back for this reason. Without `lines` it is about all of the food. Never more than what earlier
    refunds left, part by part. `liability`: when the team decides who bears it, and not the rule."""
    taken = taken or Taken()
    rule = rules.rules[reason_code]
    who = bearer(order, liability or rule.liability)
    chosen = _chosen(order, lines, taken)
    paid, left = paid_parts(order), left_of(order, taken)
    wanted: dict[Part, int] = {
        "food": _percent(_worth(order, chosen) if chosen else paid["food"], rule.food),
        "delivery": _percent(paid["delivery"], rule.delivery),
        "service": _percent(paid["service"], rule.fees),
    }
    taxed = paid["delivery"] + paid["service"]
    back = wanted["delivery"] + wanted["service"]
    wanted["vat"] = (2 * paid["vat"] * back + taxed) // (2 * taxed) if taxed else 0
    parts = {part: min(wanted[part], left[part]) for part in PARTS}
    return RefundPlan(
        reason_code=reason_code,
        amount_kobo=sum(parts.values()),
        parts={part: kobo for part, kobo in parts.items() if kobo},
        lines=chosen,
        liability=who,
        auto=rule.auto,
        **_paid_all_the_same(order, reason_code, rule, who),
    )


def by_hand(
    order: Order,
    reason_code: ReasonCode,
    amount_kobo: int,
    rules: RefundConfig,
    *,
    taken: Taken | None = None,
    lines: Sequence[RefundLine] = (),
    liability: Liability | None = None,
) -> RefundPlan:
    """An amount the team chose: at most what is left. It is taken first from what the reason is about."""
    taken = taken or Taken()
    left = left_of(order, taken)
    most = sum(left.values())
    if amount_kobo <= 0 or amount_kobo > most:
        raise ValidationFailed(
            f"At most {format_naira(most)} of this order can still be refunded"
            if most
            else "This order was refunded already",
            details={"field": "refund_amount_kobo", "refundable_kobo": most},
        )
    plan = propose(order, reason_code, rules, taken=taken, lines=lines, liability=liability)
    if plan.amount_kobo == amount_kobo:
        return plan
    first = [part for part in PARTS if plan.parts.get(part)]
    return plan.model_copy(
        update={"amount_kobo": amount_kobo, "parts": spread(amount_kobo, left, first), "auto": False}
    )


def _paid_all_the_same(
    order: Order, reason_code: ReasonCode, rule: RefundRule, who: Liability
) -> dict[str, int]:
    """The shop that prepared an order which ends now, and the rider who came for it. A shop that bears the refund gets
    nothing for the order; its rider was not to blame."""
    if order.completed_at is not None or order.is_waybill or order.is_leg:
        return {}  # completed: they were paid; a waybill's riders are paid for their own jobs
    prepared = (
        who == "platform"
        and order.accepted_at is not None
        and (order.ready_at is not None or reason_code != "no_rider")
    )
    came = order.rider_id is not None and (order.arrived_at_shop_at or order.picked_up_at) is not None
    return {
        "shop_kobo": _percent(order.settlement.restaurant_earning_kobo, rule.pay_shop) if prepared else 0,
        "rider_kobo": _percent(order.settlement.rider_pay_kobo, rule.pay_rider) if came else 0,
    }


def pay_for_coming(job: Order, rules: RefundConfig) -> int:
    """The same for a waybill's rider job, which has no refund of its own: it was called off while the rider was there."""
    came = job.rider_id is not None and job.arrived_at_shop_at is not None and job.picked_up_at is None
    if job.status != OrderStatus.CANCELLED or not came:
        return 0
    return _percent(job.settlement.rider_pay_kobo, rules.rules["cancelled_after_preparation"].pay_rider)


def long_haul(order: Order) -> int:
    """What the company that drives a waybill's package to the other city is owed, once the package is there. One that never
    arrives there is no work done."""
    w = order.waybill
    if w is None or all(m.stage != WaybillStage.AT_DESTINATION_HUB for m in w.milestones):
        return 0
    return order.settlement.carrier_cost_kobo


def share_of(plan_parts: Mapping[Part, int], amounts: Sequence[int]) -> list[dict[Part, int]]:
    """The parts of a refund that goes back to several payers (a group's bill), in the order of their amounts."""
    left: dict[Part, int] = {part: int(plan_parts.get(part, 0)) for part in PARTS}
    shares = []
    for amount in amounts:
        share = spread(amount, left)
        shares.append(share)
        left = {part: max(0, left[part] - share.get(part, 0)) for part in PARTS}
    return shares
