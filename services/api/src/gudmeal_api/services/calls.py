"""Calls between a customer and their rider that show neither one's number (ADR-0044).

With CALL_MASKING_NUMBER both see one number of ours instead of each other's. Whoever calls it is known by the number they
call from: the phone provider asks `POST /v1/webhooks/calls` where to put them through. Without a number (no contract with
a provider yet) customer and rider see each other's own number while the rider has the order."""

from __future__ import annotations

from ..domain.models import Order
from ..domain.order_rules import MOVING
from ..domain.order_state import OrderStatus
from ..domain.people import phone_forms
from ..repositories import Repositories

NOBODY_TO_CALL = (
    "This is Yummy Chops. We can't find a delivery that is on its way for the number you call from. "
    "Please write to us in the app, under Help."
)


class Calls:
    def __init__(self, repos: Repositories, number: str) -> None:
        self.repos = repos
        self.number = number

    async def connect(self, caller: str) -> str | None:
        """Whom somebody wants who calls our number: a rider the customer, a customer the rider. None without a delivery
        that is under way."""
        known = set(phone_forms(caller))
        if not known:
            return None
        under_way = await self.repos.orders.find(where=[("status", "in", sorted(s.value for s in MOVING))])
        for order in sorted(under_way, key=lambda o: o.updated_at, reverse=True):
            rider = await self.repos.riders.get(order.rider_id) if order.rider_id else None
            if rider is None:
                continue
            if _same(rider.phone, known):
                return _whom_the_rider_wants(order)
            if any(_same(phone, known) for phone in _phones_of_the_customer(order)):
                return rider.phone
        return None


def _same(phone: str | None, known: set[str]) -> bool:
    return bool(phone) and not known.isdisjoint(phone_forms(phone or ""))


def _whom_the_rider_wants(order: Order) -> str | None:
    if order.parcel is not None:
        at_the_sender = order.status == OrderStatus.RIDER_ASSIGNED
        return (order.parcel.pickup if at_the_sender else order.parcel.dropoff).phone
    address = order.delivery_address
    return (address.contact_phone if address else None) or order.customer_phone


def _phones_of_the_customer(order: Order) -> list[str | None]:
    address, parcel = order.delivery_address, order.parcel
    return [
        order.customer_phone,
        address.contact_phone if address else None,
        parcel.pickup.phone if parcel else None,
        parcel.dropoff.phone if parcel else None,
    ]
