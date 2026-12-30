"""The order watch: which orders need a person now, and how urgent it is (ADR-0040). Pure rules; `services/watch.py`
keeps the alerts, tells people and calls another rider."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Literal

from .hours import LAGOS
from .models import Fulfillment, Order, WaybillDetails, WaybillStage
from .operations import OperationsConfig, shop_lead_minutes
from .order_state import OrderStatus
from .times import COOKING, leaves_for_shop, ready_by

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
    "not_collected",
    "waybill_late",
    "stuck",
    "rider_report",
    "rider_suspended",
    "shop_rejections",
    "shop_delays",
    "rider_drops",
    "under_review",
    "requests_waiting",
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
    {
        "not_accepted",
        "prep_late",
        "no_rider",
        "rider_not_at_shop",
        "rider_silent",
        "delivery_late",
        "not_collected",
        "waybill_late",
    }
)
#: Most press more the longer nobody has looked at them, because somebody is waiting. With these it is not about minutes.
STEADY: dict[str, Priority] = {"not_collected": "normal", "waybill_late": "high"}
BY_THE_MINUTE: frozenset[str] = (ORDER_RULES - STEADY.keys()) | {"rider_report", "rider_suspended", "stuck"}
GROWS: frozenset[str] = BY_THE_MINUTE | MONEY_RULES
#: A shop that does not answer has some minutes left, and then the order is refunded: this one can't wait to become urgent.
STARTS_AT: dict[str, Priority] = {"not_accepted": "high"}
#: One alert for all orders of a mixed cart: they wait for, or are with, the same rider.
TRIP_RULES: frozenset[str] = frozenset({"no_rider", "rider_silent", "delivery_late"})
WAITING_FOR_RIDER = frozenset({S.RESTAURANT_ACCEPTED, S.PREPARING, S.READY_FOR_PICKUP})
ON_THE_WAY = frozenset({S.RIDER_ASSIGNED, S.PICKED_UP, S.IN_TRANSIT})
#: Neither about an order's steps nor about money, and over when somebody has decided.
UNTIL_DECIDED: frozenset[str] = frozenset({"under_review", "requests_waiting"})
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
#: A waybill that waits this long at its hub for the person who should collect it.
KEPT_AT_HUB = timedelta(days=3)
#: A late one that was scanned a moment ago is on its way. After this long at the same place it is news once more, also
#: when somebody has looked after it at the place before.
NOT_MOVED = timedelta(days=1)
#: Steps that the server takes by itself, and again every few minutes. After this long it does not help to try again.
SENT_ON_WITHIN = timedelta(minutes=10)
FINISHED_WITHIN = timedelta(minutes=15)
HIGH_AFTER = timedelta(minutes=10)
URGENT_AFTER = timedelta(minutes=20)


@dataclass(frozen=True, slots=True)
class Finding:
    rule: Rule
    since: datetime  # when it became a problem
    title: str
    text: str

    @property
    def priority(self) -> Priority | None:
        """None: by how long it has been like that."""
        return STEADY.get(self.rule) or STARTS_AT.get(self.rule)


def is_watched(order: Order) -> bool:
    """(A paid shop order is sent on at its time; a paid waybill waits for its sender, or for a rider.)"""
    return order.status in WATCHED or (order.is_waybill and order.status == S.PAID)


def priority_after(open_for: timedelta) -> Priority:
    if open_for >= URGENT_AFTER:
        return "urgent"
    return "high" if open_for >= HIGH_AFTER else "normal"


def again_after(rule: str) -> timedelta:
    """An alert that somebody took, or said is solved, and whose reason is still there stands out again after this long
    without another word from our team. Soon where people wait by the minute; later where an answer takes hours, or days."""
    if rule in BY_THE_MINUTE:
        return timedelta(minutes=30)
    return REVIEW_TAKES if rule in UNTIL_DECIDED else timedelta(days=1)


def over_because(rule: str, order: Order) -> str:
    """Why an alert about this order is over, for its notes."""
    if order.cancelled_at is not None and order.completed_at is None:
        return "the order was called off"
    if rule == "stuck":
        return "the order goes on"
    if order.status in (S.DELIVERED, S.COMPLETED, S.PARTIALLY_REFUNDED, S.REFUNDED):
        return "the customer has it" if order.fulfillment == Fulfillment.PICKUP else "it was delivered"
    if order.status == S.DISPUTED:
        return "the team is looking into the order"
    rider = order.rider_name if order.rider_id else None
    there = order.arrived_at_shop_at is not None or order.status != S.RIDER_ASSIGNED
    return {
        "not_accepted": f"{order.restaurant_name} accepted it",
        "prep_late": "it is ready" if order.ready_at is not None else "the shop got more time",
        "no_rider": f"{rider} took it" if rider else "it is not time to call a rider yet",
        "rider_not_at_shop": (f"{rider} is at the pickup" if there else "the shop needed more time")
        if rider
        else "another rider is looked for",
        "rider_silent": "we can see the rider again" if rider else "another rider is looked for",
        "rider_report": f"{rider} has the order now" if order.status in ON_THE_WAY else "the order is over",
        "waybill_late": "it has arrived",
    }.get(rule, "its reason is gone")


def called(order: Order) -> str:
    """An order in a sentence for our team. A package comes from no shop, and a waybill's rider job names its waybill."""
    if order.is_leg:
        return f"the rider job {order.short_code} of {order.restaurant_name}"
    if order.is_parcel:
        return f"package {order.short_code}"
    return f"order {order.short_code} from {order.restaurant_name}"


def order_findings(
    order: Order, cfg: OperationsConfig, now: datetime, *, seen_at: datetime | None = None
) -> list[Finding]:
    """What is wrong with this order right now. `seen_at`: when its rider's phone last said where it is."""
    code, shop, what = order.short_code, order.restaurant_name, called(order)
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
            f"Nobody has taken {what} yet. Operations can choose a rider on the order page.",
        )
    if order.status in ON_THE_WAY and order.rider_id is not None:
        rider = order.rider_name or "The rider"
        since = order.rider_assigned_at or order.updated_at
        if order.status == S.RIDER_ASSIGNED and order.arrived_at_shop_at is None:
            check(
                "rider_not_at_shop",
                leaves_for_shop(order, shop_lead_minutes(cfg.riders))
                + timedelta(minutes=cfg.riders.to_shop_minutes),
                "A rider is not at the pickup",
                f"{rider} took {what} but has not reached the pickup.",
            )
        check(
            "rider_silent",
            max(seen_at or since, since) + timedelta(minutes=cfg.riders.silent_minutes),
            "A rider's phone is silent",
            f"We don't know where {rider} is with {what}. Call them.",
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
            f"{what[0].upper()}{what[1:]} should have arrived by now.",
        )
    if (
        order.status == S.READY_FOR_PICKUP
        and order.fulfillment == Fulfillment.PICKUP
        and order.ready_at is not None
        and not order.is_waybill
    ):
        check(
            "not_collected",
            max(order.ready_at, order.scheduled_for or order.ready_at)
            + timedelta(minutes=cfg.delivery.not_collected_minutes),
            "An order was not collected",
            f"Order {code} is ready at {shop}, and the customer has not come for it. Call them, or decide on the order "
            "page what happens with it.",
        )
    if order.waybill is not None and is_watched(order):
        since, text = _waybill_overdue(order.waybill, now)
        check("waybill_late", since, "A waybill is late", f"Waybill {order.waybill.tracking_code} {text}")
    return found


def _waybill_overdue(w: WaybillDetails, now: datetime) -> tuple[datetime, str]:
    """From when somebody has to look after it, and what is wrong then."""
    if w.stage == WaybillStage.READY_FOR_COLLECTION:
        came = max((m.at for m in w.milestones if m.stage == w.stage), default=None)
        if came is not None:
            return came + KEPT_AT_HUB, (
                f"waits at {w.destination_hub_name}, and nobody has collected it. Call the sender and {w.recipient.name}."
            )
    expected = datetime.combine(w.eta_to + timedelta(days=1), time.min, LAGOS)
    stuck = max((m.at for m in w.milestones), default=expected) + NOT_MOVED
    if expected < stuck <= now:
        expected = stuck
    if w.stage in (None, WaybillStage.AWAITING_DROPOFF):
        return expected, (
            f"was paid, but the package has not been brought to {w.origin_hub_name}. Call the sender: they can still "
            "bring it, or get their money back."
        )
    where = {
        WaybillStage.PICKUP_SCHEDULED: "has not been collected from the sender",
        WaybillStage.PICKED_UP: f"has not reached {w.origin_hub_name}",
        WaybillStage.AT_ORIGIN_HUB: f"is still at {w.origin_hub_name}",
        WaybillStage.DEPARTED: f"has not reached {w.destination_hub_name}. Ask {w.carrier_name}",
    }.get(w.stage, f"has not reached {w.recipient.name}")
    return expected, f"should have arrived in {w.destination_city_name} by now: it {where}."
