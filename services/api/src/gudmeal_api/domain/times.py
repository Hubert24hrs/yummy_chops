"""When an order should be ready, when a rider has to be called for it and when it will arrive (ADR-0040). Pure
functions: the services measure the way and save what comes out."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from .models import Fulfillment, Order
from .order_state import OrderStatus

S = OrderStatus
#: At the shop's counter or the sender's door.
HAND_OVER = timedelta(minutes=3)
#: A shop that is past its time will need at least this much more: nobody knows how much.
STILL_COOKING = timedelta(minutes=5)
#: Each further shop of a trip.
NEXT_SHOP = timedelta(minutes=5)
#: What was ready first does not wait longer than this for a rider because another shop takes longer.
FIRST_WAITS = timedelta(minutes=10)
#: For a package that is collected at a time, the search for a rider starts this long before it.
PARCEL_DISPATCH_LEAD = timedelta(minutes=30)


def ready_by(order: Order) -> datetime | None:
    """When the shop said it would be ready; None before it accepted, and for packages."""
    if order.accepted_at is None or order.prep_minutes is None or order.is_parcel or order.is_waybill:
        return None
    return order.accepted_at + timedelta(minutes=order.prep_minutes)


def is_late(order: Order, now: datetime) -> bool:
    """The shop is past the time it gave."""
    due = ready_by(order)
    return due is not None and order.ready_at is None and order.status in COOKING and now > due


COOKING = frozenset({S.RESTAURANT_ACCEPTED, S.PREPARING, S.RIDER_ASSIGNED})


def is_overdue(order: Order, now: datetime) -> bool:
    """The customer reads a time that is over. Not once the rider is outside, because then they read that; and a waybill,
    which takes days, has dates of its own."""
    at = order.estimated_delivery_at
    return at is not None and at < now and order.arrived_at_door_at is None and not order.is_waybill


def handed_over_from(order: Order) -> datetime | None:
    """Since when it is ready, or for a package that is booked for later (a rider is called for it earlier): when its sender
    wants it to be collected."""
    if order.ready_at is None or order.scheduled_for is None or not order.is_parcel:
        return order.ready_at
    return max(order.ready_at, order.scheduled_for)


def can_be_collected(order: Order, now: datetime) -> datetime:
    """When a rider (or the customer) can have it, as far as we know."""
    if (ready := handed_over_from(order)) is not None:
        return ready
    due = ready_by(order)
    if due is None:
        return now
    return due if due > now else now + STILL_COOKING


def call_rider_at(orders: Sequence[Order], lead_minutes: int, now: datetime) -> datetime:
    """When to look for a rider for these orders: one, or those of a trip that their shops accepted and nobody collects
    yet. So that the rider arrives as the last one is ready, but what is ready first does not get cold. A shop that is
    past its time could be finished any moment. For a package the search begins when it is passed on to us."""
    ready = [now if is_late(o, now) or o.is_parcel else can_be_collected(o, now) for o in orders]
    if not ready:
        return now
    last = max(ready) - timedelta(minutes=lead_minutes) - NEXT_SHOP * (len(ready) - 1)
    return min(last, min(ready) + FIRST_WAITS) if len(ready) > 1 else last


def leaves_for_shop(order: Order, lead_minutes: int) -> datetime:
    """From when its rider should be on the way to the shop: since they took it, but nobody has to wait there long for
    food that the shop needs more time for."""
    taken = order.rider_assigned_at or order.updated_at
    ready = handed_over_from(order) or ready_by(order)
    return taken if ready is None else max(taken, ready - timedelta(minutes=lead_minutes))


def arrives_without_rider(orders: Sequence[Order], now: datetime, buffer_minutes: int) -> datetime:
    """Nobody collects these yet: ready, some minutes until a rider is there, and the ride."""
    ready = max(max(can_be_collected(o, now), now) for o in orders)
    ride = max((o.travel_minutes or 0) for o in orders)
    return ready + timedelta(minutes=buffer_minutes + ride) + NEXT_SHOP * (len(orders) - 1)


def arrives_with_rider(
    now: datetime, stops: Sequence[tuple[float, datetime]], ride_minutes: float
) -> datetime:
    """A rider's way: to each place still to collect from (minutes from the one before, and when it can be collected),
    then `ride_minutes` to the door."""
    at = now
    for minutes, ready in stops:
        at = max(at + timedelta(minutes=minutes), ready) + HAND_OVER
    return at + timedelta(minutes=ride_minutes)


def not_before_wished(orders: Sequence[Order], at: datetime) -> datetime:
    """An order for later is not brought before its time."""
    wished = [o.scheduled_for for o in orders if o.scheduled_for is not None and not o.is_parcel]
    return max([at, *wished])


def is_for_collection(order: Order) -> bool:
    return order.fulfillment == Fulfillment.PICKUP
