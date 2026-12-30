"""When orders arrive, kept up to date while they are cooked, collected and ridden (ADR-0040). The one place that writes
an order's expected time and tells the customer when it moves a lot. The rules are in domain/times.py."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from ..domain.geo import GeoPoint
from ..domain.models import Order, OrderEvent
from ..domain.notices import Notice
from ..domain.order_state import ActorType, OrderStatus
from ..domain.pricing import PricingConfig
from ..domain.times import (
    arrives_with_rider,
    arrives_without_rider,
    can_be_collected,
    is_for_collection,
    not_before_wished,
)
from ..domain.trips import quickest_order
from ..domain.watch import ON_THE_WAY, WAITING_FOR_RIDER, WATCHED
from ..domain.wording import takes_longer
from ..maps import MapsService, RouteEstimate
from ..repositories import Repositories, Transaction, to_doc
from .limits import OperationsLimits
from .notices import Notifier

S = OrderStatus
#: Smaller moves are not written: the screens show whole minutes, and every write is read by somebody.
WORTH_WRITING = timedelta(minutes=2)


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Way:
    """How a rider gets to the customer from where they are."""

    arrives_at: datetime
    heading_for: GeoPoint  # the next place to collect from, or the door
    leg: RouteEstimate  # the ride there

    def minutes(self, now: datetime) -> int:
        return max(1, round((self.arrives_at - now).total_seconds() / 60))


class Arrivals:
    def __init__(
        self, repos: Repositories, limits: OperationsLimits, maps: MapsService, notifier: Notifier
    ) -> None:
        self.repos = repos
        self.limits = limits
        self.maps = maps
        self.notifier = notifier

    async def together(self, order: Order) -> list[Order]:
        """The orders that arrive with this one: those of its trip that the same rider has, or, as long as nobody has
        it, those that their shops have accepted and nobody has. Read fresh."""
        ids = [order.id]
        if order.trip_id:
            found = await self.repos.orders.find(where=[("trip_id", "==", order.trip_id)], limit=20)
            ids = [o.id for o in found] or ids
        fresh = await self.repos.orders.get_many(ids)
        order = fresh.get(order.id, order)
        same = [
            o
            for o in fresh.values()
            if o.rider_id == order.rider_id
            and o.status in (ON_THE_WAY if order.rider_id else WAITING_FOR_RIDER)
            and o.fulfillment == order.fulfillment
        ]
        return sorted(same, key=lambda o: (o.created_at, o.id))

    # ---- working it out ----------------------------------------------------------------------------------------
    def _ride(self, order: Order, cfg: PricingConfig) -> int:
        """Minutes from the shop to the door: as quoted, or (older orders) estimated."""
        if order.travel_minutes is not None:
            return order.travel_minutes
        if order.delivery_address is None:
            return 0
        return self.maps.estimate(
            order.restaurant_location, order.delivery_address.location, cfg
        ).duration_minutes

    async def without_rider(self, orders: Sequence[Order], now: datetime) -> datetime:
        """These wait for a rider (or for the customer, who collects them)."""
        if all(is_for_collection(o) for o in orders):
            return max(can_be_collected(o, now) for o in orders)
        cfg = await self.repos.get_pricing_config()
        known = [o.model_copy(update={"travel_minutes": self._ride(o, cfg)}) for o in orders]
        buffer = max(
            cfg.parcel.pickup_eta_minutes if o.is_parcel else cfg.dispatch_buffer_minutes for o in orders
        )
        return arrives_without_rider(known, now, buffer)

    async def with_rider(
        self, orders: Sequence[Order], here: GeoPoint, now: datetime, *, live: str | None = None
    ) -> Way:
        """These are with one rider, who is `here`. `live`: the rider whose way is being followed: the ride is then
        measured on the road; otherwise it is estimated, which costs nothing."""
        cfg = await self.repos.get_pricing_config()
        door = next((o.delivery_address.location for o in orders if o.delivery_address), here)

        async def ride(a: GeoPoint, b: GeoPoint, *, moving: bool) -> RouteEstimate:
            if live is None:
                return self.maps.estimate(a, b, cfg)
            return await (self.maps.live_route(live, a, b, cfg) if moving else self.maps.route(a, b, cfg))

        stops = quickest_order(
            here,
            [o for o in orders if o.status == S.RIDER_ASSIGNED],
            door,
            lambda o: o.restaurant_location,
            lambda a, b: float(self.maps.estimate(a, b, cfg).duration_minutes),
        )
        at, first, legs = here, None, []
        for i, stop in enumerate(stops):
            leg = await ride(at, stop.restaurant_location, moving=i == 0)
            first = first or leg
            there = stop.arrived_at_shop_at is not None and i == 0
            legs.append((0.0 if there else float(leg.duration_minutes), can_be_collected(stop, now)))
            at = stop.restaurant_location
        last = await ride(at, door, moving=not stops)
        return Way(
            arrives_at=arrives_with_rider(now, legs, last.duration_minutes),
            heading_for=stops[0].restaurant_location if stops else door,
            leg=first or last,
        )

    async def expected(self, orders: Sequence[Order], now: datetime) -> datetime | None:
        """From what is on record: the shops' times, and where the rider last was."""
        if not orders:
            return None
        rider = await self.repos.riders.get(orders[0].rider_id) if orders[0].rider_id else None
        if rider is not None and rider.last_location is not None:
            at = (await self.with_rider(orders, rider.last_location, now)).arrives_at
        else:
            at = await self.without_rider(orders, now)
        return not_before_wished(orders, at)

    async def after(
        self, order: Order, changes: dict[str, Any], now: datetime
    ) -> tuple[datetime | None, list[Order]]:
        """When it will arrive once these changes are made, for news that says so; and the other orders it comes with."""
        others = [o for o in await self.together(order) if o.id != order.id]
        return await self.expected([*others, order.model_copy(update=changes)], now), others

    # ---- writing it down ---------------------------------------------------------------------------------------
    async def renew(self, order: Order, *, tell: bool = False) -> None:
        """Something changed: the shop needs longer, the food is ready, a rider took it or dropped out."""
        now = utcnow()
        orders = await self.together(order)
        at = await self.expected(orders, now)
        if at is not None:
            await self.apply(orders, at, now, tell=tell)

    async def renew_for_news(self, order: Order) -> datetime | None:
        """A rider took it. The news of that says when it arrives, so the customer does not get a second notice about the
        time. Returns that time."""
        now = utcnow()
        orders = await self.together(order)
        at = await self.expected(orders, now)
        if at is not None:
            for o in orders:
                await self.repos.orders.update(o.id, {"estimated_delivery_at": at, "told_delivery_at": at})
        return at

    async def promise(self, orders: Sequence[Order], at: datetime) -> None:
        """The shops of a trip accept one after another, and each may move the arrival of all: as long as they do, it is
        what we promise, not a delay."""
        for o in orders:
            if o.estimated_delivery_at != at or o.told_delivery_at != at:
                await self.repos.orders.update(
                    o.id,
                    {"estimated_delivery_at": at, "promised_delivery_at": at, "told_delivery_at": at},
                )

    async def apply(
        self, orders: Sequence[Order], at: datetime, now: datetime, *, tell: bool = False
    ) -> None:
        """Save the new time, and tell the customer when it is much later than they were last told (`tell`: whenever it
        is later). One notice for a trip."""
        at = not_before_wished(orders, at)
        for o in orders:
            if o.estimated_delivery_at is None or abs(o.estimated_delivery_at - at) >= WORTH_WRITING:
                await self.repos.orders.update(o.id, {"estimated_delivery_at": at})
        told = max((o.told_delivery_at for o in orders if o.told_delivery_at is not None), default=None)
        if told is None or orders[0].is_leg:
            return  # nothing was promised yet; a waybill tells its customer itself
        if any(o.arrived_at_door_at is not None for o in orders):
            return  # the rider is outside, and waits for somebody to come to the door
        cfg = await self.limits.get()
        limit = WORTH_WRITING if tell else timedelta(minutes=cfg.delivery.tell_customer_minutes)
        if at - told < limit:
            return
        paths = [f"orders/{o.id}" for o in orders]

        async def fn(tx: Transaction) -> bool:
            docs = [d for d in [await tx.get(p) for p in paths] if d is not None]
            fresh = [Order.model_validate(d) for d in docs]
            if any(o.status not in WATCHED for o in fresh):
                return False  # it has just arrived, or was called off
            if any(o.told_delivery_at is not None and at - o.told_delivery_at < limit for o in fresh):
                return False  # another server told them in the meantime
            for o in fresh:
                tx.update(f"orders/{o.id}", {"told_delivery_at": at, "estimated_delivery_at": at})
                note = OrderEvent.note(
                    o,
                    "late_told",
                    actor_type=ActorType.SYSTEM,
                    actor_id="arrivals",
                    at=now,
                    arrives_at=at.isoformat(),
                )
                tx.create(f"order_events/{note.id}", to_doc(note))
            return True

        if await self.repos.store.run_transaction(fn):
            first = orders[0]
            await self.notifier.notify_user(
                first.customer_id,
                *takes_longer(first, at, now),
                {"order_id": first.id, "status": first.status.value},
                kind=Notice.ORDER,
            )
