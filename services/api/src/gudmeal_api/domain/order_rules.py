"""What people may still do with an order (ADR-0040). The one place that says so: the server checks it when somebody
tries, and every screen reads the answer from `order.actions` instead of having rules of its own."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .models import Fulfillment, Order, OrderChange, WaybillStage
from .order_state import SO_FAR, ActorType, OrderStatus, can_transition
from .times import COOKING

S = OrderStatus
NOT_PAID = frozenset({S.DRAFT, S.PENDING_PAYMENT})
#: The shop has it and no rider has collected it.
AT_THE_SHOP = frozenset({S.RESTAURANT_ACCEPTED, S.PREPARING, S.READY_FOR_PICKUP, S.RIDER_ASSIGNED})
#: The shop has it, and nobody is on the way to collect it.
WAITING = frozenset({S.RESTAURANT_ACCEPTED, S.PREPARING, S.READY_FOR_PICKUP})
MOVING = frozenset({S.RIDER_ASSIGNED, S.PICKED_UP, S.IN_TRANSIT})
UNDERWAY = frozenset({S.PAID, S.SUBMITTED_TO_RESTAURANT, *AT_THE_SHOP, *MOVING})
#: The stages of a waybill in which its sender still has the package.
WITH_THE_SENDER = (None, WaybillStage.AWAITING_DROPOFF, WaybillStage.PICKUP_SCHEDULED)
DISPUTE_HOURS = 48  # orders completed before the limit was kept on the order


# ---- the rider of an order ------------------------------------------------------------------------------------


def may_choose_rider(order: Order) -> bool:
    """The team can, from when the shop accepts it until it is collected."""
    return order.fulfillment == Fulfillment.DELIVERY and order.status in AT_THE_SHOP


def may_take_rider_off(order: Order) -> bool:
    return order.rider_id is not None and order.status == S.RIDER_ASSIGNED


# ---- the customer ---------------------------------------------------------------------------------------------


def free_window(order: Order, now: datetime) -> bool:
    """The shop accepted a moment ago, and the team lets customers change their mind for some minutes."""
    return (
        order.cancel_until is not None
        and now < order.cancel_until
        and order.status in (S.RESTAURANT_ACCEPTED, S.PREPARING)
    )


def waited_too_long(order: Order) -> bool:
    """No rider was found for long: the customer was offered to cancel, and there is still none."""
    return order.cancel_offered_at is not None and order.rider_id is None and order.status in WAITING


def customer_may_cancel(order: Order, now: datetime) -> bool:
    if order.is_leg:
        return False
    if order.status in NOT_PAID:
        return True
    if order.is_waybill:
        w = order.waybill
        return order.status == S.PAID and w is not None and w.stage in WITH_THE_SENDER and not w.pickup_taken
    if order.is_parcel:
        return order.status in (S.PAID, S.READY_FOR_PICKUP) and order.rider_id is None
    if order.status in (S.PAID, S.SUBMITTED_TO_RESTAURANT):
        return True
    return free_window(order, now) or waited_too_long(order)


def may_edit_instructions(order: Order) -> bool:
    """Until it is delivered. A waybill's address belongs to its rider jobs."""
    return (
        order.fulfillment == Fulfillment.DELIVERY
        and order.delivery_address is not None
        and not (order.is_leg or order.is_waybill)
        and (order.status in NOT_PAID or order.status in UNDERWAY)
    )


def dispute_deadline(order: Order) -> datetime | None:
    if order.dispute_until is not None:
        return order.dispute_until
    return order.completed_at + timedelta(hours=DISPUTE_HOURS) if order.completed_at else None


def may_say_not_received(order: Order, now: datetime) -> bool:
    if order.is_leg or order.status not in (S.DELIVERED, S.COMPLETED, S.PARTIALLY_REFUNDED):
        return False
    until = dispute_deadline(order)
    return until is None or now <= until


def customer_actions(order: Order, now: datetime) -> dict[str, bool]:
    shop_order = not (order.is_parcel or order.is_waybill)
    over = order.status not in NOT_PAID and order.status not in UNDERWAY
    return {
        "pay": order.status in NOT_PAID and not order.paid_by_shares,
        "cancel": customer_may_cancel(order, now),
        "edit_instructions": may_edit_instructions(order),
        "reorder": shop_order and over and bool(order.lines),
        "review": order.status in (S.COMPLETED, S.PARTIALLY_REFUNDED) and not order.reviewed,
        "report_problem": order.status not in NOT_PAID,
        "not_received": order.fulfillment == Fulfillment.DELIVERY and may_say_not_received(order, now),
    }


# ---- the shop -------------------------------------------------------------------------------------------------


def may_change_items(order: Order) -> bool:
    """The shop has taken it and is not finished: it can still say that something is sold out."""
    return order.status in COOKING and order.ready_at is None and needs_ready(order)


def open_changes(order: Order) -> list[OrderChange]:
    """What the shop ran out of, and the customer has not decided about yet."""
    return [c for c in order.changes if c.state == "waiting"]


def shop_actions(order: Order) -> dict[str, bool]:
    new = order.status == S.SUBMITTED_TO_RESTAURANT
    unfinished = order.status in COOKING and order.ready_at is None
    return {
        "accept": new,
        "reject": new,
        "preparing": order.status == S.RESTAURANT_ACCEPTED,
        "ready": unfinished and not open_changes(order),
        "more_time": unfinished,
        "change_items": may_change_items(order),
        "cannot_fulfil": order.status in AT_THE_SHOP,
        "handover": order.status == S.READY_FOR_PICKUP and order.fulfillment == Fulfillment.PICKUP,
    }


# ---- the rider ------------------------------------------------------------------------------------------------


def may_hand_back(order: Order) -> bool:
    """Before it is collected. After that only the team decides what happens to it."""
    return order.status == S.RIDER_ASSIGNED


def needs_ready(order: Order) -> bool:
    """A shop has to say that an order is ready before a rider can collect it. Packages are ready as they are."""
    return not order.is_parcel and not order.is_waybill


def may_collect(order: Order, *, ready_first: bool = True) -> bool:
    """Whether the rider can take it with them now. `ready_first`: the shop has to say that it is ready (a setting)."""
    waits = ready_first and needs_ready(order) and order.ready_at is None
    return order.status == S.RIDER_ASSIGNED and not waits and not open_changes(order)


# ---- the team -------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Move:
    to: OrderStatus
    label: str
    needs_refund_amount: bool = False
    needs_confirmation: bool = False

    def view(self) -> dict[str, object]:
        return {
            "to": self.to.value,
            "label": self.label,
            "needs_refund_amount": self.needs_refund_amount,
            "needs_confirmation": self.needs_confirmation,
        }


CALL_OFF = Move(S.REFUND_PENDING, "Cancel and refund the customer")
DELIVERED = Move(S.DELIVERED, "Delivered", needs_confirmation=True)
REVIEW = Move(S.DISPUTED, "Stop it and look into it")
REFUND = Move(S.REFUND_PENDING, "Refund the customer", needs_refund_amount=True)


def _never_arrived(order: Order) -> bool:
    """It was stopped on the way: completing it says that it did arrive."""
    return order.delivered_at is None and order.completed_at is None


def no_refund_now(order: Order) -> str | None:
    """Why nobody can ask for money back for this order now, in words for our team; None when somebody can."""
    if order.is_leg:
        return "This is a rider's job for a waybill. Its money is on the waybill itself."
    if can_transition(order.status, S.REFUND_PENDING, ActorType.STAFF):
        return None
    if order.status in NOT_PAID:
        return "This order is not paid yet."
    if order.status == S.CANCELLED:
        return "This order ended before it was paid for. Money that comes in late goes back by itself."
    if order.status == S.REFUND_PENDING:
        return "A refund for this order is not finished yet. Another one can be asked for after it."
    if order.status == S.REFUNDED:
        return "Everything was given back already."
    return f"The order is {SO_FAR[order.status]}. Choose “{REVIEW.label}” on its page first."


def staff_moves(order: Order) -> list[Move]:
    """The steps the team can take for somebody else, only those that make sense now. Riders are put on an order and
    taken off it with their own buttons."""
    if order.is_waybill:  # its steps are taken at the hubs
        return {
            S.DRAFT: [Move(S.CANCELLED, "Cancel the booking")],
            S.PENDING_PAYMENT: [Move(S.CANCELLED, "Cancel the booking")],
            S.PAID: [CALL_OFF],
            S.IN_TRANSIT: [REVIEW],
            S.DELIVERED: [Move(S.COMPLETED, "Complete it"), REVIEW],
            S.COMPLETED: [REVIEW, REFUND],
            S.DISPUTED: [Move(S.COMPLETED, "Complete it", needs_confirmation=_never_arrived(order)), REFUND],
            S.PARTIALLY_REFUNDED: [REVIEW, REFUND],
        }.get(order.status, [])
    call_off = Move(S.CANCELLED, "Cancel this rider job") if order.is_leg else CALL_OFF
    asking = bool(open_changes(order))  # the customer is deciding about something that is sold out
    ready = [] if asking or order.ready_at is not None else [Move(S.READY_FOR_PICKUP, "Mark as ready")]
    status = order.status
    if status in NOT_PAID:
        return [Move(S.CANCELLED, "Cancel the order")]
    if status == S.PAID:
        return [CALL_OFF]
    if status == S.SUBMITTED_TO_RESTAURANT:
        return [Move(S.RESTAURANT_ACCEPTED, "Accept it for the shop"), CALL_OFF]
    if status == S.RESTAURANT_ACCEPTED:
        return [Move(S.PREPARING, "Being prepared"), *ready, CALL_OFF]
    if status == S.PREPARING:
        return [*ready, CALL_OFF]
    if status == S.READY_FOR_PICKUP:
        collected = [Move(S.COMPLETED, "Handed over to the customer", needs_confirmation=True)]
        return [*(collected if order.fulfillment == Fulfillment.PICKUP else []), call_off]
    if status == S.RIDER_ASSIGNED:
        return [
            *ready,
            *([] if asking else [Move(S.PICKED_UP, "The rider has collected it")]),
            call_off,
        ]
    if status == S.PICKED_UP:
        return [Move(S.IN_TRANSIT, "On the way"), DELIVERED, call_off if order.is_leg else REVIEW]
    if status == S.IN_TRANSIT:
        return [DELIVERED, call_off if order.is_leg else REVIEW]
    if order.is_leg:
        return []
    if status == S.DELIVERED:
        return [Move(S.COMPLETED, "Complete the order"), REVIEW]
    if status == S.COMPLETED:
        return [REVIEW, REFUND]
    if status == S.DISPUTED:
        return [
            Move(
                S.COMPLETED,
                "It is settled: complete the order",
                needs_confirmation=_never_arrived(order),
            ),
            Move(
                S.REFUND_PENDING,
                "Refund the customer",
                needs_refund_amount=order.completed_at is not None,
            ),
        ]
    if status == S.PARTIALLY_REFUNDED:
        return [REVIEW, REFUND]
    return []
