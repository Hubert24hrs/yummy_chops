"""Rider dispatch: offers with timeouts, acceptance, decline, manual assignment, rider availability & location. A rider
gets an order, or loses it, in one transaction with their own record and the assignment (ADR-0040)."""

from __future__ import annotations

import logging
import math
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from ..domain.dispatch import (
    IN_WORDS,
    DispatchConfig,
    RankedRider,
    Way,
    acceptance_rate,
    go_together,
    ineligibility_reasons,
    left_the_trip,
    rank_riders,
    turned_down,
    way_of,
)
from ..domain.geo import GeoPoint, geohash_decode, geohash_encode, haversine_km
from ..domain.models import (
    AssignmentStatus,
    DeliveryAssignment,
    Fulfillment,
    Order,
    OrderEvent,
    RiderProfile,
    RiderStatus,
    Vertical,
)
from ..domain.notices import Notice, PhoneApp
from ..domain.order_rules import may_choose_rider, may_collect, may_take_rider_off, needs_ready
from ..domain.order_state import SO_FAR, ActorType, OrderStatus
from ..domain.times import call_rider_at, can_be_collected, ready_by
from ..domain.trips import navigation_url, quickest_order
from ..domain.watch import TASK_WATCH_ORDER
from ..domain.wording import almost_there, at_time
from ..errors import (
    Conflict,
    DomainError,
    InvalidTransition,
    NotFound,
    PermissionDenied,
    RiderNotSuitable,
    ValidationFailed,
)
from ..ledger.audit import AuditLog
from ..logging_setup import log_event
from ..maps import MapsService
from ..repositories import Repositories, Transaction, to_doc, valid_doc_id
from ..security.rbac import Permission, Principal, require, require_rider
from .arrivals import Arrivals
from .infra import Emitter, TaskQueue
from .limits import OperationsLimits
from .notices import Notifier
from .orders import OrderService

logger = logging.getLogger(__name__)
S = OrderStatus
TASK_OFFER_TIMEOUT = "/internal/tasks/dispatch-offer-timeout"
TASK_DISPATCH_RETRY = "/internal/tasks/dispatch-retry"
DISPATCHABLE = {S.RESTAURANT_ACCEPTED, S.PREPARING, S.READY_FOR_PICKUP}
ACTIVE_DELIVERY = {S.RIDER_ASSIGNED, S.PICKED_UP, S.IN_TRANSIT}
#: Orders of a trip that a rider taking the trip's offer will collect (some shops may still have to accept theirs).
TRIP_JOINABLE = {S.PAID, S.SUBMITTED_TO_RESTAURANT, *DISPATCHABLE}
#: For ordering a trip's stops: road distance is about this much longer than straight, at this average speed.
ROAD_FACTOR = 1.35
AVG_KMH = 22.0
#: After this many rounds with nobody to ask, ops are alerted; dispatch keeps trying, just less often.
MAX_ATTEMPTS = 8
RETRY_SECONDS = 60
SLOW_RETRY_SECONDS = 120
#: A step of the search that is this late is not coming (its task was lost, or failed): the repair job takes over.
LOST_AFTER = timedelta(minutes=2)
#: A rider whose offer ran out (not declined) can be asked again after this long, so a small fleet never runs out.
REOFFER_AFTER = timedelta(minutes=5)
#: Each round with nobody close enough looks this much further from the pickup, up to MAX_PICKUP_RADIUS_KM.
RADIUS_STEP_KM = 3.0
MAX_PICKUP_RADIUS_KM = 30.0
#: Idle online riders are kept at this geohash precision (6 ≈ 1.2 km x 0.6 km cell), never more precisely.
COARSE_GEOHASH = 6
#: An order that is over for this long, and its rider still counts as busy with it: the event that ends the job was lost.
JOB_LOST_AFTER = timedelta(minutes=5)
#: What is kept of where an offline rider with no delivery is: nothing (no tracking outside active deliveries).
NO_LOCATION: dict[str, Any] = {"last_location": None, "last_location_at": None, "geohash": None}
#: How long an online rider whose app went quiet (closed, or stopped by the phone to save battery) may still be told
#: about a job by a notice on their phone, going by where they last were.
ASLEEP_FOR = timedelta(hours=1)
#: This close to the shop the rider is there, when the phone knows its position well enough.
AT_THE_SHOP_KM = 0.15
#: ... and has been there for this long: others only ride past. (A phone that lies still says so every minute.)
STANDS_THERE = timedelta(seconds=45)
GOOD_ACCURACY_M = 100.0
#: Why a rider has an order that our team gave them, when nobody typed more.
CHOSEN = "Chosen by our team"
#: Not worth a timer: the search may begin now.
SOON = timedelta(seconds=30)
EndedBy = Literal["rider", "staff", "watch", "system"]
#: Whether this rider may have these orders, next to those they have in hand. Raises when not.
Suits = Callable[[RiderProfile, Sequence[Order], Sequence[Order]], None]
NOT_ACTIVE = "Your rider account is not active, so you cannot take deliveries. Please contact support."


class _AnotherWay(InvalidTransition):
    """The rider took something else since they were asked, and this does not go with it."""


def utcnow() -> datetime:
    return datetime.now(UTC)


def coarse_cell(point: GeoPoint) -> GeoPoint:
    """The centre of the coarse cell a point is in: all that is kept of an online rider who is not on a delivery."""
    lat, lng, _, _ = geohash_decode(geohash_encode(point.lat, point.lng, COARSE_GEOHASH))
    return GeoPoint(lat=round(lat, 5), lng=round(lng, 5))


def _start_of(order: Order, now: datetime) -> tuple[str, GeoPoint]:
    """Where an offer's job starts, as every rider who is asked may know it. The sender of a package is a private person:
    their name and street are for the rider who takes the job."""
    if order.parcel is not None and not order.is_leg:
        sender, at = order.parcel.pickup, can_be_collected(order, now)
        when = f" {at_time(at, now)}" if at > now else ""  # booked for later
        return f"Package pickup in {sender.area or sender.city}{when}", coarse_cell(sender.location)
    if order.leg_kind == "first_mile":  # a waybill, collected from its sender
        return order.restaurant_name, coarse_cell(order.restaurant_location)
    return order.restaurant_name, order.restaurant_location


class DispatchService:
    def __init__(
        self,
        repos: Repositories,
        orders: OrderService,
        *,
        tasks: TaskQueue,
        notifier: Notifier,
        emitter: Emitter,
        limits: OperationsLimits,
        arrivals: Arrivals,
        audit: AuditLog,
        offer_timeout_seconds: int = 45,
        reoffer_after_seconds: int | None = None,
        config: DispatchConfig | None = None,
        maps: MapsService | None = None,
        call_number: str = "",
    ) -> None:
        self.repos = repos
        self.orders = orders
        self.tasks = tasks
        self.notifier = notifier
        self.emitter = emitter
        self.limits = limits
        self.arrivals = arrivals
        self.audit = audit
        self.offer_timeout = offer_timeout_seconds
        self.reoffer_after = (
            REOFFER_AFTER if reoffer_after_seconds is None else timedelta(seconds=reoffer_after_seconds)
        )
        self.cfg = config or DispatchConfig()
        self.maps = maps or MapsService(None)
        self.call_number = call_number or None  # customer and rider call this one (services/calls.py)

    # ============================================================================ rider self-service
    async def rider_profile(self, principal: Principal) -> RiderProfile:
        require_rider(principal)
        profile = await self.repos.riders.get(principal.uid)
        if profile is None:
            raise NotFound("Rider profile not found")
        return profile

    async def _active_deliveries(self, profile: RiderProfile) -> list[Order]:
        """The rider's deliveries in progress, read from the orders themselves (as `/v1/rider/deliveries` does):
        the profile's `active_order_ids` is a counter for the job limit and could miss an order (a large trip, or
        an order joining the trip while another one is being delivered)."""
        found = await self.orders.list_for_rider(profile.uid, list(ACTIVE_DELIVERY), limit=100)
        return sorted(found, key=lambda o: (o.created_at, o.id))

    async def set_availability(self, principal: Principal, online: bool) -> RiderProfile:
        profile = await self.rider_profile(principal)
        if online and profile.status == RiderStatus.SUSPENDED:
            raise PermissionDenied(NOT_ACTIVE)
        if online and profile.status != RiderStatus.ACTIVE:
            raise PermissionDenied("You can go online once the team has checked your ID card")
        changes: dict[str, Any] = {"is_online": online}
        if not online and not await self._active_deliveries(profile):
            changes.update(NO_LOCATION)  # with a delivery in progress it goes when that delivery ends
        await self.repos.riders.update(principal.uid, changes)
        if online and not profile.is_online:
            await self.sweep()  # jobs waiting for a rider are offered now, not at the next retry
        return profile.model_copy(update=changes)

    async def update_location(
        self, principal: Principal, point: GeoPoint, accuracy_m: float | None = None
    ) -> None:
        """Rider location pings, with privacy rules (no tracking outside active deliveries):

        * offline riders with no delivery are not tracked at all (pings are rejected);
        * online without a delivery, only a coarse cell (~600 m) is kept, enough to offer nearby jobs;
        * the precise position is stored and shown to the customer only during an active delivery, and for all
          of it: a rider who switches to offline on the way is still followed until that delivery ends.
        """
        profile = await self.rider_profile(principal)
        active = await self._active_deliveries(profile)
        if not profile.is_online and not active:
            raise InvalidTransition("Go online to share your location")
        now = utcnow()
        was_stale = (
            profile.last_location_at is None
            or (now - profile.last_location_at).total_seconds() > self.cfg.max_location_age_seconds
        )
        heard_since = now if was_stale or profile.heard_since is None else profile.heard_since

        async def fn(tx: Transaction) -> bool:
            path = self.repos.riders.path(principal.uid)
            doc = await tx.get(path) or {}
            busy = bool(active)
            # Did their last delivery end while this was on its way?
            if busy and not doc.get("active_order_ids"):
                docs = [await tx.get(f"orders/{o.id}") for o in active]
                orders = [Order.model_validate(d) for d in docs if d is not None]
                busy = any(o.rider_id == principal.uid and o.status in ACTIVE_DELIVERY for o in orders)
            if not busy and not doc.get("is_online"):
                return False
            stored, precision = (point, 7) if busy else (coarse_cell(point), COARSE_GEOHASH)
            place = {"last_location": to_doc(stored), "last_location_at": now, "heard_since": heard_since}
            tx.update(path, {**place, "geohash": geohash_encode(stored.lat, stored.lng, precision)})
            return True

        if not await self.repos.store.run_transaction(fn):
            return
        for trip in _trips(active):
            await self._follow(principal, trip, point, accuracy_m, now)
        if was_stale and not active:
            await self.sweep()  # the rider just became visible to dispatch again

    async def _follow(
        self,
        principal: Principal,
        orders: list[Order],
        point: GeoPoint,
        accuracy_m: float | None,
        now: datetime,
    ) -> None:
        """Live tracking of one trip for its customer: where the rider is and when they arrive. The position also tells us
        that they are at a shop, or close to the door."""
        exact = accuracy_m is None or accuracy_m <= GOOD_ACCURACY_M
        before = {o.id: await self._tracked(o.id, principal.uid) for o in orders}
        near: dict[str, datetime | None] = {}
        for o in orders:
            near[o.id] = before[o.id].get("near_since")
            if exact:
                close = haversine_km(point, o.restaurant_location) <= AT_THE_SHOP_KM
                near[o.id] = (near[o.id] or now) if close and o.status == S.RIDER_ASSIGNED else None
        orders = [await self._maybe_there(principal, o, near[o.id], now) for o in orders]
        way = await self.arrivals.with_rider(orders, point, now, live=principal.uid)
        minutes = way.minutes(now)
        target = f"{way.heading_for.lat:.5f},{way.heading_for.lng:.5f}"
        shown = []
        for order in orders:
            prev = before[order.id]
            coming = "at_shop" if order.arrived_at_shop_at else "to_shop"
            if await self._show_place(
                order,
                principal.uid,
                {
                    "rider_location": to_doc(point),
                    "updated_at": now,
                    "status": order.status.value,
                    "phase": coming if order.status == S.RIDER_ASSIGNED else "to_you",
                    "arrives_at": way.arrives_at,
                    "eta_minutes": minutes,
                    "eta_source": way.leg.source,
                    # The way is measured every few minutes (Routes calls cost money, positions arrive every few
                    # seconds); in between the last one still shows, as long as it leads to the same place.
                    "route_polyline": way.leg.polyline
                    or (prev.get("route_polyline") if prev.get("target") == target else None),
                    "target": target,
                    "near_since": near[order.id],
                    "accuracy_m": accuracy_m,
                    "customer_id": order.customer_id,
                    "active": True,
                },
            ):
                shown.append(order)
        if not (orders := shown):
            return
        await self.arrivals.apply(orders, way.arrives_at, now)
        close = (await self.limits.get()).delivery.almost_there_minutes
        first = orders[0]
        if (
            minutes <= close
            and not first.is_leg
            and all(o.status != S.RIDER_ASSIGNED and o.near_told_at is None for o in orders)
        ):
            await self.notifier.notify_user(
                first.customer_id,
                *almost_there(first),
                {"order_id": first.id, "status": first.status.value},
                kind=Notice.ORDER,
                once=f"{first.id}:near",
            )
            for order in orders:
                await self.repos.orders.update(order.id, {"near_told_at": now})

    async def _tracked(self, order_id: str, rider_uid: str) -> dict[str, Any]:
        """What was last known of this rider on their way with this order."""
        tracking = await self.repos.get_tracking(order_id) or {}
        return tracking if tracking.get("rider_id") == rider_uid and tracking.get("active") else {}

    async def _show_place(self, order: Order, rider_uid: str, place: dict[str, Any]) -> bool:
        """Saved for its customer, unless it was given to somebody else while the way was measured: they would see the old
        rider's place as the new one's."""

        async def fn(tx: Transaction) -> bool:
            doc = await tx.get(f"orders/{order.id}")
            current = Order.model_validate(doc) if doc is not None else None
            if current is None or current.rider_id != rider_uid or current.status not in ACTIVE_DELIVERY:
                return False
            tx.set(self.repos.tracking_path(order.id), {"order_id": order.id, "rider_id": rider_uid, **place})
            return True

        return await self.repos.store.run_transaction(fn)

    async def _maybe_there(
        self, principal: Principal, order: Order, near_since: datetime | None, now: datetime
    ) -> Order:
        """A rider who stands at the shop has arrived there, whether they press the button or not."""
        if order.arrived_at_shop_at is not None or near_since is None or now - near_since < STANDS_THERE:
            return order
        try:
            return await self.orders.rider_arrived(principal, order.id, "shop", noticed=near_since)
        except (InvalidTransition, NotFound, PermissionDenied):  # collected, or given away, just now
            logger.info("order moved on", extra={"extra_fields": {"order_id": order.id}})
            return order

    async def pending_offers(self, principal: Principal) -> list[DeliveryAssignment]:
        require_rider(principal)
        offers = await self.repos.assignments.find(
            where=[("rider_id", "==", principal.uid), ("status", "==", AssignmentStatus.OFFERED.value)],
            limit=100,  # some may have run out and not been cleared yet
        )
        now = utcnow()
        return sorted((o for o in offers if o.expires_at > now), key=lambda o: o.expires_at)

    # ============================================================================ dispatch engine
    async def start(self, order_id: str, *, count_round: bool = True) -> DeliveryAssignment | None:
        """Offer the job to the best available rider, once it is time to call one (domain/times.py). With nobody to ask, a
        counted round schedules the next try; an opportunistic look (`count_round=False`, from `sweep`) changes nothing:
        the scheduled try is still due."""
        order = await self.repos.orders.get(order_id)
        if order is None or order.fulfillment != Fulfillment.DELIVERY or order.status not in DISPATCHABLE:
            return None
        if order.rider_id:
            return None
        now = utcnow()
        trip = await self.orders.trip_orders(order)
        # Every offer and job there ever was for the orders of this trip.
        made = await self.repos.assignments.find(where=[("order_id", "in", [o.id for o in trip])])

        def ran_out(a: DeliveryAssignment) -> bool:
            """Also when nobody closed it, because its timer was lost."""
            late = a.status == AssignmentStatus.OFFERED and a.expires_at <= now
            return late or a.status == AssignmentStatus.EXPIRED

        # A trip offer is recorded on one of its orders: a rider who declined it (or let it run out) declined this
        # order too.
        previous = [
            a
            for a in made
            if a.order_id == order_id
            or (order_id in a.trip_order_ids and (a.status == AssignmentStatus.DECLINED or ran_out(a)))
        ]
        said_no = {a.rider_id for a in previous if turned_down(a)}
        # Nor is who gave the rest of this trip back, unless the team chose them again.
        on_it = {a.rider_id for a in made if a.status == AssignmentStatus.ACCEPTED}
        said_no |= {a.rider_id for a in made if left_the_trip(a)} - on_it
        if len(trip) > 1:
            # One rider collects a mixed cart's orders (ADR-0031): the rider already on this trip takes this one too,
            # unless that rider had this order and handed it back (or can no longer take it): then it is offered as
            # usual.
            on_trip = next(
                (o for o in trip if o.rider_id and o.status in ACTIVE_DELIVERY and o.rider_id not in said_no),
                None,
            )
            # Not once they have collected what there was and left for the door: a shop that accepts that late would
            # send them back with food getting cold, so its order is offered on its own.
            left = on_trip is not None and any(
                o.rider_id == on_trip.rider_id and o.status == S.IN_TRANSIT for o in trip
            )
            if on_trip is not None and not left and await self.join_trip(order, str(on_trip.rider_id)):
                return None
        if any(a.status == AssignmentStatus.OFFERED and not ran_out(a) for a in made):
            return None  # an offer is already outstanding: one for any order of the trip stands for all of it
        # A rider is called so that they arrive as the food is ready, not to stand and wait for it.
        waiting = [o for o in trip if o.rider_id is None and o.status in DISPATCHABLE]
        due = call_rider_at(waiting, (await self.limits.get()).riders.call_lead_minutes or 0, now)
        if due - now > SOON:
            if count_round:
                seconds = math.ceil((due - now).total_seconds())
                await self._plan(order_id, TASK_DISPATCH_RETRY, {"order_id": order_id}, seconds)
                for o in waiting:
                    if o.search_since is not None:  # the shop asked for more time: nobody is looking for now
                        await self.repos.orders.update(o.id, {"search_since": None})
            return None
        await self._begin_search(waiting, now)
        # Riders who declined or handed the job back are not asked again; a rider whose offer just ran out is
        # skipped for a while (they may be away from the phone), then asked again. One whose app was closed at the
        # time waits for nothing: `_asleep` keeps them from being asked twice, and once the app is back it is theirs.
        resting = [
            a for a in previous if ran_out(a) and not a.unseen and now - a.expires_at < self.reoffer_after
        ]
        excluded = said_no | {a.rider_id for a in resting}
        excluded.add(order.customer_id)  # they hold the delivery code: nobody delivers to themselves
        riders = await self.repos.riders.find(
            where=[("is_online", "==", True), ("status", "==", RiderStatus.ACTIVE.value)], limit=500
        )
        # The whole trip: this order and the others of the cart still waiting for a rider (some shops may not have
        # accepted theirs yet; those join the rider's trip when they do).
        jobs = [order] + [
            o for o in trip if o.id != order.id and o.rider_id is None and o.status in TRIP_JOINABLE
        ]
        in_hand = await self._in_hand(riders, now)
        # One question at a time: whoever is being asked about something else answers that first.
        asked = await self._being_asked(now)
        excluded_now = excluded | asked.keys()
        # Nobody close enough last round (a small fleet, or a pickup far from every rider): look further each time.
        # Found on a phone test: a package picked up in Ajah never reached the only rider, 11.5 km away in Ikate.
        base = self.cfg.max_pickup_radius_km
        farthest = max(base, MAX_PICKUP_RADIUS_KM)
        radius = min(base + RADIUS_STEP_KM * order.dispatch_attempts, farthest)
        cfg = replace(self.cfg, max_pickup_radius_km=radius)
        best = await self._best_rider(jobs, riders, cfg=cfg, exclude=excluded_now, in_hand=in_hand)
        # Someone with the app running further away goes first: the next rounds look that far.
        asleep = best is None and not await self._best_rider(
            jobs,
            riders,
            cfg=replace(cfg, max_pickup_radius_km=farthest),
            exclude=excluded,
            in_hand=in_hand,
        )
        if asleep:
            # Nobody with the app running can take it: ask someone whose phone can still be told.
            best = await self._best_rider(
                jobs,
                [r for r in riders if self._asleep(r, now)],
                cfg=replace(cfg, max_location_age_seconds=int(ASLEEP_FOR.total_seconds())),
                exclude=excluded_now,
                in_hand=in_hand,
                by_notice=True,
            )
        if best is None:
            if not count_round:
                return None
            soon = await self._best_rider(jobs, riders, cfg=cfg, exclude=excluded, in_hand=in_hand)
            if soon is not None:  # somebody can take it, once they have answered
                seconds = math.ceil((asked.get(soon.rider_id, now) - now).total_seconds()) + 1
                await self._plan(order_id, TASK_DISPATCH_RETRY, {"order_id": order_id}, seconds)
                return None
            attempts = order.dispatch_attempts + 1
            await self.repos.orders.update(order_id, {"dispatch_attempts": attempts})
            if attempts == MAX_ATTEMPTS:  # the order watch tells the team; dispatch keeps looking, less often
                log_event(logger, "dispatch exhausted", logging.WARNING, order_id=order_id)
            delay = RETRY_SECONDS if attempts < MAX_ATTEMPTS else SLOW_RETRY_SECONDS
            # A rider who missed the offer can be asked again soon: come back as soon as that wait is over.
            waits = [(self.reoffer_after - (now - a.expires_at)).total_seconds() for a in resting]
            if waits:
                delay = max(1, min(delay, math.ceil(min(waits))))
            await self._plan(order_id, TASK_DISPATCH_RETRY, {"order_id": order_id}, delay)
            return None
        rider = next(r for r in riders if r.uid == best.rider_id)
        dropoff = order.delivery_address.location if order.delivery_address else order.restaurant_location
        planned = quickest_order(
            rider.last_location, jobs, dropoff, lambda o: o.restaurant_location, self._leg_cost
        )
        place, near = _start_of(order, now)
        if len(jobs) > 1:
            job = f"{len(jobs)} pickups ({', '.join(o.restaurant_name for o in planned)}) · one customer"
        else:  # a package's place says what is to be done by itself, and so does a waybill's
            job = place if order.vertical == Vertical.PARCEL else f"Pickup at {place}"
        assignment = await self._make_offer(
            DeliveryAssignment(
                id=f"{order.trip_id or order.id}-{len(made) + 1}",
                order_id=order_id,
                rider_id=best.rider_id,
                status=AssignmentStatus.OFFERED,
                attempt=len(previous) + 1,
                score=best.score,
                distance_to_restaurant_km=best.distance_to_restaurant_km,
                restaurant_name=place,
                job=job,
                pickup=near,
                dropoff_area=order.delivery_address.area if order.delivery_address else None,
                payout_kobo=sum(o.settlement.rider_pay_kobo for o in jobs),
                offered_at=now,
                expires_at=now + timedelta(seconds=self.offer_timeout),
                by_notice=asleep,
                trip_id=order.trip_id,
                trip_order_ids=[o.id for o in jobs] if len(jobs) > 1 else [],
                pickups=[
                    {
                        "order_id": o.id,
                        "name": o.restaurant_name,
                        "address": o.restaurant_address,
                        "location": to_doc(o.restaurant_location),
                    }
                    for o in planned
                ]
                if len(jobs) > 1
                else [],
            ),
            len(made) + 1,
        )
        if assignment is None:
            return None
        try:
            await self._count_offers(rider.uid, 1)
        except Exception:  # only a note about the rider: the offer stands, and they must hear of it
            logger.exception("offer not counted", extra={"extra_fields": {"offer": assignment.id}})
        words = [job]
        if len(jobs) == 1:
            away = "from where you last were" if asleep else "away"
            words.append(f"{best.distance_to_restaurant_km} km {away}")
        await self.notifier.notify_user(
            best.rider_id,
            "New delivery offer",
            " · ".join([*words, f"{self.offer_timeout} seconds to answer"]),
            {"assignment_id": assignment.id, "order_id": order_id},
            kind=Notice.JOB_OFFER,
            until=assignment.expires_at,
        )
        return assignment

    async def _make_offer(self, offer: DeliveryAssignment, number: int) -> DeliveryAssignment | None:
        """Offers of a job are numbered: two searches at the same moment want the same number, and only one gets it. None
        for the other: that offer stands for both."""
        job = offer.id.rsplit("-", 1)[0]
        while True:
            offer = offer.model_copy(update={"id": f"{job}-{number}"})
            # The timer first: an offer without one stays open for ever, and its rider is never asked for this order
            # again.
            await self._plan(
                offer.order_id, TASK_OFFER_TIMEOUT, {"assignment_id": offer.id}, self.offer_timeout
            )
            try:
                await self.repos.assignments.create(offer)
                return offer
            except Conflict:
                there = await self.repos.assignments.get(offer.id)
                if there is None:
                    return None
                if there.rider_id == offer.rider_id and there.offered_at == offer.offered_at:
                    return offer  # our own: the database repeated the write by itself
                if there.status == AssignmentStatus.OFFERED:
                    return None
                number += 1  # one that is over, while an older one was deleted

    async def _begin_search(self, orders: Iterable[Order], now: datetime) -> None:
        """Since when these wait for a rider: the customer, the shop and the team can see it."""
        limits = await self.limits.get()

        for order in orders:
            path = f"orders/{order.id}"
            if order.search_since is not None:
                continue

            async def fn(tx: Transaction, path: str = path) -> bool:
                doc = await tx.get(path)
                if doc is None or doc.get("rider_id") or doc.get("search_since"):
                    return False  # somebody took it in the meantime
                tx.update(path, {"search_since": now})
                return True

            if await self.repos.store.run_transaction(fn):
                for minutes in (limits.riders.no_rider_minutes, limits.delivery.no_rider_choice_minutes):
                    await self.tasks.enqueue(
                        TASK_WATCH_ORDER, {"order_id": order.id}, delay_seconds=minutes * 60 + 1
                    )

    async def _plan(self, order_id: str, task: str, payload: dict[str, Any], seconds: int) -> None:
        """Set the timer for the next step of an order's search, and note on the order when it is due. An order has one
        search: the step planned last is the one that counts, and `sweep` takes over from one that never came."""
        due = utcnow() + timedelta(seconds=seconds)
        # The timer first: when it cannot be set, the order still names the step that is being tried again.
        await self.tasks.enqueue(task, {**payload, "due": due.isoformat()}, delay_seconds=seconds)
        await self.repos.orders.update(order_id, {"dispatch_due_at": due})

    async def _in_hand(self, riders: Iterable[RiderProfile], now: datetime) -> dict[str, list[Way]]:
        """What those of them who are on a delivery have, from the orders themselves: their own list could still name one
        that is over."""
        ids = [order_id for rider in riders for order_id in rider.active_order_ids]
        found: dict[str, list[Way]] = {}
        for order in (await self.repos.orders.get_many(ids)).values() if ids else ():
            if order.rider_id is not None and order.status in ACTIVE_DELIVERY:
                found.setdefault(order.rider_id, []).append(way_of(order, now))
        return found

    async def _being_asked(self, now: datetime) -> dict[str, datetime]:
        """The riders who have an offer in front of them, and until when they can answer."""
        offers = await self.repos.assignments.find(
            where=[("status", "==", AssignmentStatus.OFFERED.value)], limit=1000
        )
        return {a.rider_id: a.expires_at for a in offers if a.expires_at > now}

    async def _best_rider(
        self,
        jobs: Sequence[Order],
        riders: list[RiderProfile],
        *,
        cfg: DispatchConfig,
        exclude: set[str],
        in_hand: Mapping[str, Sequence[Way]],
        by_notice: bool = False,
    ) -> RankedRider | None:
        """The best of these riders for the orders of an offer, with `by_notice` only those whose phone can be told."""
        order, now = jobs[0], utcnow()
        for candidate in rank_riders(
            riders,
            restaurant_location=order.restaurant_location,
            delivery_distance_km=order.distance_km or 0.0,
            now=now,
            cfg=cfg,
            exclude=exclude,
            in_hand=in_hand,
            new=[way_of(o, now) for o in jobs],
        ):
            if by_notice and not await self.notifier.can_reach(candidate.rider_id, PhoneApp.RIDER):
                continue
            return candidate
        return None

    def _silent(self, rider: RiderProfile, at: datetime) -> bool:
        """At that time the app had not been heard from for a few minutes. (Without a position they went offline, which
        only the app can do.)"""
        seen = rider.last_location_at
        return seen is not None and (at - seen).total_seconds() > self.cfg.max_location_age_seconds

    def _asleep(self, rider: RiderProfile, now: datetime) -> bool:
        """Online, but silent. Asked once: after an offer they did not answer, not again until the app is back."""
        seen = rider.last_location_at
        if seen is None or not self._silent(rider, now):
            return False
        return rider.missed_offer_at is None or rider.missed_offer_at < seen

    async def _count_offers(
        self, rider_id: str, change: int = 0, *, answered: bool = False, **more: Any
    ) -> None:
        """In a transaction: two orders may be looked at in the same moment, and both offers count. Once an offer is
        `answered` (or ran out) the acceptance rate is worked out again."""
        path = self.repos.riders.path(rider_id)

        async def fn(tx: Transaction) -> None:
            doc = await tx.get(path)
            if doc is None:
                return
            received = max(0, int(doc.get("offers_received") or 0) + change)
            changes: dict[str, Any] = {"offers_received": received, **more}
            if answered:
                changes["acceptance_rate"] = acceptance_rate(int(doc.get("offers_accepted") or 0), received)
            tx.update(path, changes)

        await self.repos.store.run_transaction(fn)

    # ============================================================================ who has the job
    async def accept_offer(self, principal: Principal, assignment_id: str) -> Order:
        require_rider(principal)
        offer = await self.repos.assignments.get(assignment_id) if valid_doc_id(assignment_id) else None
        if offer is None or offer.rider_id != principal.uid:
            raise NotFound("Offer not found")
        if offer.status == AssignmentStatus.ACCEPTED:
            order = await self.orders.get(offer.order_id)
            if order.rider_id == principal.uid:
                return order  # the answer to their first tap was lost
        # The offer was for the whole trip: its other orders that are waiting for a rider are theirs now too (the rest
        # join when their shops accept them).
        ids = dict.fromkeys([offer.order_id, *offer.trip_order_ids])
        try:
            given = await self._give(
                principal.uid,
                list(ids),
                offer_id=assignment_id,
                who=principal.uid,
                suits=self._goes_with_the_rest,
            )
        except _AnotherWay:
            # Not a no: they took something else since we asked them. Somebody else is asked now.
            if await self._take_back(offer, "took something else"):
                await self._restart(offer)
            raise
        return given[0]

    def _goes_with_the_rest(self, rider: RiderProfile, new: Sequence[Order], theirs: Sequence[Order]) -> None:
        now = utcnow()
        if not go_together([way_of(o, now) for o in theirs], [way_of(o, now) for o in new], self.cfg):
            raise _AnotherWay(
                "You have another delivery that does not go with this one. Bring that one first."
            )

    async def _give(
        self,
        rider_uid: str,
        order_ids: Sequence[str],
        *,
        who: str,
        offer_id: str | None = None,
        by_team: bool = False,
        reason: str | None = None,
        suits: Suits | None = None,
    ) -> list[Order]:
        """These orders are this rider's now: the first one (or it fails and nothing happens) and those of its trip that
        wait for a rider. One step with the rider's list and the assignments, so that nobody else can take one in the same
        moment. The team may also give what another rider has and did not collect yet. `suits` is asked in the same step,
        with what the rider has in hand then."""
        now = utcnow()
        actor = ActorType.STAFF if by_team else ActorType.SYSTEM
        actor_id = who if by_team else "dispatch"
        free = {*DISPATCHABLE, S.RIDER_ASSIGNED} if by_team else DISPATCHABLE

        instead = "Our team chose another rider" + (f": {reason}" if reason not in (None, CHOSEN) else "")

        async def fn(tx: Transaction) -> tuple[list[tuple[Order, OrderStatus, OrderEvent]], dict[str, str]]:
            offer = None
            if offer_id is not None:
                doc = await tx.get(f"delivery_assignments/{offer_id}")
                if doc is None:
                    raise NotFound("Offer not found")
                offer = DeliveryAssignment.model_validate(doc)
            doc = await tx.get(f"rider_profiles/{rider_uid}")
            if doc is None:
                raise NotFound("Rider profile not found")
            rider = RiderProfile.model_validate(doc)
            if rider.status != RiderStatus.ACTIVE:
                # Suspended (or turned down) after the offer went out: the same test going online uses.
                raise PermissionDenied(NOT_ACTIVE)
            if offer is not None and (offer.status != AssignmentStatus.OFFERED or offer.expires_at <= now):
                raise InvalidTransition("This offer is no longer available")
            docs = [await tx.get(f"orders/{oid}") for oid in order_ids]
            if docs[0] is None:
                raise NotFound("Order not found")
            first, *rest = [Order.model_validate(d) for d in docs if d is not None]
            if first.rider_id and not by_team:
                raise InvalidTransition("This order already has a rider")
            if first.status not in free:
                raise InvalidTransition(f"This order can't get a rider now: it is {SO_FAR[first.status]}")
            others = [i for i in rider.active_order_ids if i not in order_ids]
            if not by_team and offer is not None and len(others) >= self.cfg.max_active_deliveries:
                raise InvalidTransition("You have reached the maximum number of active deliveries")
            orders = [first] + [
                o
                for o in rest
                if o.status in free and o.rider_id != rider_uid and (by_team or o.rider_id is None)
            ]
            if suits is not None:
                in_hand = [Order.model_validate(d) for i in others if (d := await tx.get(f"orders/{i}"))]
                theirs = [o for o in in_hand if o.rider_id == rider_uid and o.status in ACTIVE_DELIVERY]
                suits(rider, orders, theirs)
            former = {o.id: o.rider_id for o in orders if o.rider_id}
            before = {uid: await tx.get(f"rider_profiles/{uid}") for uid in set(former.values())}
            # --- everything is read: now the writes
            given = []
            for order in orders:
                at = now
                if order.rider_id:
                    updates, event = self._without_rider(order, actor, actor_id, instead, now, by="staff")
                    OrderService.write_transition(tx, order.id, updates, event)
                    if order.assignment_id:
                        ended = {"status": AssignmentStatus.CANCELLED.value, "ended_by": "staff"}
                        tx.update(
                            f"delivery_assignments/{order.assignment_id}",
                            {**ended, "decline_reason": instead, "responded_at": now},
                        )
                    order = Order.model_validate({**order.model_dump(), **updates})
                    at = now + timedelta(milliseconds=1)  # the history shows it after the other one left
                if offer is not None and order.id == first.id:
                    job_id = offer.id
                    tx.update(
                        f"delivery_assignments/{job_id}",
                        {"status": AssignmentStatus.ACCEPTED.value, "responded_at": now, "accepted_at": now},
                    )
                else:
                    job = _job_for(rider, order, now)
                    job_id = job.id
                    tx.create(f"delivery_assignments/{job_id}", to_doc(job))
                updates, event = OrderService.build_transition(
                    order,
                    S.RIDER_ASSIGNED,
                    actor_type=actor,
                    actor_id=actor_id,
                    reason=reason,
                    patch={
                        "rider_id": rider.uid,
                        "rider_name": rider.name,
                        "rider_phone": rider.phone,
                        "call_number": self.call_number,
                        "rider_vehicle": rider.vehicle.value,
                        "rider_assigned_at": now,
                        "assignment_id": job_id,
                        "wait_told_at": None,
                        "cancel_offered_at": None,
                    },
                    metadata={
                        "rider_id": rider.uid,
                        "rider_name": rider.name,
                        "assignment_id": job_id,
                        **({"changed_rider": True} if order.rider_changes else {}),
                        **({"manual": True} if by_team else {}),
                    },
                    now=at,
                )
                OrderService.write_transition(tx, order.id, updates, event)
                given.append((Order.model_validate({**order.model_dump(), **updates}), order.status, event))
            for uid, doc in before.items():
                if doc is not None:
                    left = _without(
                        RiderProfile.model_validate(doc), [i for i, r in former.items() if r == uid]
                    )
                    tx.update(f"rider_profiles/{uid}", left)
            new = [o.id for o in orders if o.id not in rider.active_order_ids]
            changes: dict[str, Any] = {"active_order_ids": [*rider.active_order_ids, *new]}
            if offer is not None:
                accepted = rider.offers_accepted + 1
                changes["offers_accepted"] = accepted
                changes["acceptance_rate"] = acceptance_rate(accepted, rider.offers_received)
            tx.update(f"rider_profiles/{rider.uid}", changes)
            return given, former

        given, former = await self.repos.store.run_transaction(fn)
        for oid, uid in former.items():
            await self._stop_tracking(oid, uid)
        arrives = await self.arrivals.renew_for_news(given[0][0])
        for i, (order, previous, event) in enumerate(given):
            if arrives is not None:
                order = order.model_copy(update={"estimated_delivery_at": arrives})
            # The customer hears of the rider once, not for every shop of a mixed cart.
            await self.orders.after_transition(order, previous, event, tell_customer=i == 0)
            await self.notifier.notify_restaurant(
                order.restaurant_id,
                "Rider assigned",
                f"{order.rider_name} is coming for order {order.short_code}",
                {"order_id": order.id},
            )
            await self._on_record("rider_assigned", order, who, reason, rider_id=rider_uid, offer_id=offer_id)
        for uid in dict.fromkeys(former.values()):
            theirs = [o for o, _, _ in given if former.get(o.id) == uid]
            for o in theirs:
                await self._on_record("rider_removed", o, who, reason, rider_id=uid, by="staff")
            await self.notifier.notify_user(
                uid,
                "Delivery given to another rider",
                f"You do not need to collect order {', '.join(o.short_code for o in theirs)} any more",
                {"order_id": theirs[0].id},
                kind=Notice.JOB,
            )
        return [o for o, _, _ in given]

    def _without_rider(
        self,
        order: Order,
        actor: ActorType,
        actor_id: str,
        reason: str,
        now: datetime,
        *,
        by: EndedBy,
        **facts: Any,
    ) -> tuple[dict[str, Any], OrderEvent]:
        """The order goes back to where it was before its rider: with the shop, ready or not."""
        return OrderService.build_transition(
            order,
            S.READY_FOR_PICKUP if order.ready_at else S.PREPARING,
            actor_type=actor,
            actor_id=actor_id,
            reason=reason,
            patch={
                "rider_id": None,
                "rider_name": None,
                "rider_phone": None,
                "call_number": None,
                "rider_vehicle": None,
                "rider_assigned_at": None,
                "assignment_id": None,
                "arrived_at_shop_at": None,
                "rider_changes": order.rider_changes + 1,
                "search_since": None,
                "wait_told_at": now,
            },
            metadata={
                "unassigned_rider": order.rider_id,
                "rider_name": order.rider_name,
                "by": by,
                **facts,
            },
            now=now,
        )

    async def join_trip(self, order: Order, rider_uid: str) -> Order | None:
        """Give an order of a mixed cart to the rider already doing its trip (ADR-0031): they agreed to every shop
        of the trip when they took the offer. Nothing happens if the rider can no longer take it, or if it does not go
        with what they have for another customer by now."""

        def suits(rider: RiderProfile, new: Sequence[Order], theirs: Sequence[Order]) -> None:
            self._goes_with_the_rest(rider, new, [o for o in theirs if o.trip_id != order.trip_id])

        try:
            [updated] = await self._give(rider_uid, [order.id], who="dispatch", suits=suits)
        except (InvalidTransition, NotFound, PermissionDenied):
            return None
        await self.notifier.notify_user(
            rider_uid,
            "Another pickup on your trip",
            f"Collect order {order.short_code} at {order.restaurant_name} too",
            {"order_id": order.id},
            kind=Notice.JOB,
        )
        return updated

    async def decline_offer(
        self, principal: Principal, assignment_id: str, reason: str | None, code: str | None = None
    ) -> None:
        require_rider(principal)
        assignment = await self.repos.assignments.get(assignment_id)
        if assignment is None or assignment.rider_id != principal.uid:
            raise NotFound("Offer not found")
        if not await self._close_offer(assignment_id, AssignmentStatus.DECLINED, reason, code):
            return
        await self._restart(assignment)
        await self._count_offers(principal.uid, answered=True)

    async def _take_back(self, offer: DeliveryAssignment, reason: str) -> bool:
        """We need no answer from them any more. That says nothing about them: it does not count as an offer."""
        if not await self._close_offer(offer.id, AssignmentStatus.CANCELLED, reason):
            return False
        try:
            await self._count_offers(offer.rider_id, -1, answered=True)
        except Exception:  # only a note about the rider: what comes next must not wait for it
            logger.exception("offer not counted", extra={"extra_fields": {"offer": offer.id}})
        return True

    async def _close_offer(
        self,
        assignment_id: str,
        status: AssignmentStatus,
        reason: str | None = None,
        code: str | None = None,
    ) -> bool:
        now = utcnow()

        async def fn(tx: Transaction) -> bool:
            doc = await tx.get(f"delivery_assignments/{assignment_id}")
            if doc is None or doc.get("status") != AssignmentStatus.OFFERED.value:
                return False
            closed: dict[str, Any] = {"status": status.value, "responded_at": now, "decline_reason": reason}
            if code is not None:
                closed["reason_code"] = code
            if status == AssignmentStatus.CANCELLED:
                closed["ended_by"] = "system"
            tx.update(f"delivery_assignments/{assignment_id}", closed)
            return True

        return await self.repos.store.run_transaction(fn)

    async def manual_assign(
        self,
        principal: Principal,
        order_id: str,
        rider_uid: str,
        reason: str | None = None,
        *,
        override: bool = False,
    ) -> Order:
        """The team chooses the rider, also instead of one who has not collected the order yet. In a mixed cart's trip
        they get every order of it that is still at its shop."""
        require(principal, Permission.DISPATCH_MANUAL)
        rider = await self.repos.riders.get(rider_uid)
        if rider is None or rider.status != RiderStatus.ACTIVE:
            raise ValidationFailed("Rider is not active")
        order = await self.orders.get(order_id)
        if order.customer_id == rider_uid:
            raise ValidationFailed("This is the rider's own order: someone else must deliver it")
        if order.rider_id == rider_uid:
            return order
        if not may_choose_rider(order):
            raise InvalidTransition(
                "A rider can be chosen from when the shop accepts the order until it is collected"
            )
        others = [o for o in await self.orders.trip_orders(order) if o.id != order_id]
        trip = {o.id for o in others}

        def suits(rider: RiderProfile, new: Sequence[Order], theirs: Sequence[Order]) -> None:
            now = utcnow()
            against = ineligibility_reasons(
                rider,
                restaurant_location=order.restaurant_location,
                delivery_distance_km=order.distance_km or 0.0,
                now=now,
                cfg=self.cfg,
                in_hand=[way_of(o, now) for o in theirs if o.id not in trip],  # the rest of it goes with it
                new=[way_of(o, now) for o in new],
            )
            if against:
                problems = [IN_WORDS[code] for code in against]
                raise RiderNotSuitable(
                    f"{rider.name} may not be right for this delivery. {'. '.join(problems)}.",
                    details={"problems": problems},
                )

        if not override:  # before anything changes; and again in the moment they get it
            suits(
                rider,
                [order, *(o for o in others if may_choose_rider(o))],
                await self._active_deliveries(rider),
            )
        for o in (order, *others):
            await self._withdraw_offers(o.id, look_again=False)
        try:
            updated, *more = await self._give(
                rider_uid,
                [order_id, *(o.id for o in others)],
                who=principal.uid,
                by_team=True,
                reason=reason or CHOSEN,
                suits=None if override else suits,
            )
        except DomainError:  # its offer is gone: somebody has to be asked again
            await self.start(order_id)
            raise
        places = ", ".join(dict.fromkeys(o.restaurant_name for o in (updated, *more)))
        await self.notifier.notify_user(
            rider_uid, "Delivery assigned", f"Pickup at {places}", {"order_id": order_id}, kind=Notice.JOB
        )
        return updated

    async def unassign(
        self, principal: Principal, order_id: str, reason: str, code: str | None = None
    ) -> Order:
        """The rider cannot bring it, or the team takes them off: before it is collected. In a trip this counts for
        everything that they have not collected yet, so that one rider brings the rest too. Only when a shop is closed do
        they keep the other orders (and when an app from before the reasons hands one back)."""
        if principal.can(Permission.DISPATCH_MANUAL):
            order = await self.orders.get(order_id)
        else:  # one they gave back already, and did not hear of it, is not theirs any more: that is what they are told
            order = await self.orders.rider_order(principal, order_id)
        if not may_take_rider_off(order):
            raise InvalidTransition("Order has no rider to unassign before pickup")
        theirs = principal.uid == order.rider_id
        only_this = theirs and code in (None, "shop_closed")
        trip = [] if only_this else [o.id for o in await self.orders.trip_orders(order) if o.id != order_id]
        taken = await self.take_off(
            order.rider_id,
            [order_id, *trip],
            by="rider" if theirs else "staff",
            who=principal.uid,
            reason=reason,
            code=code,
            needed=[order_id],
        )
        return next(o for o in taken if o.id == order_id)

    async def take_off(
        self,
        rider_uid: str,
        order_ids: Sequence[str],
        *,
        by: EndedBy,
        who: str,
        reason: str,
        code: str | None = None,
        needed: Iterable[str] = (),
    ) -> list[Order]:
        """This rider does not bring these orders after all (those that they have not collected). One step with their list
        and the assignments; the customer and the shops hear of it, and another rider is looked for. Nothing happens when
        one of those `needed` moved on in the meantime, or when the watch meant somebody who is at a shop now."""
        now = utcnow()
        actor = ActorType.STAFF if by == "staff" else ActorType.SYSTEM

        async def fn(tx: Transaction) -> list[tuple[Order, OrderStatus, OrderEvent]]:
            rdoc = await tx.get(f"rider_profiles/{rider_uid}")
            docs = [await tx.get(f"orders/{oid}") for oid in order_ids]
            orders = [Order.model_validate(d) for d in docs if d is not None]
            orders = [o for o in orders if o.rider_id == rider_uid and o.status == S.RIDER_ASSIGNED]
            if not orders or {*needed} - {o.id for o in orders}:
                raise InvalidTransition("Order has no rider to unassign before pickup")
            if by == "watch" and any(o.arrived_at_shop_at is not None for o in orders):
                raise InvalidTransition("The rider is at the pickup")
            taken = []
            for order in orders:
                updates, event = self._without_rider(
                    order, actor, who, reason, now, by=by, **({"reason_code": code} if code else {})
                )
                OrderService.write_transition(tx, order.id, updates, event)
                if order.assignment_id:
                    tx.update(
                        f"delivery_assignments/{order.assignment_id}",
                        {
                            "status": AssignmentStatus.CANCELLED.value,
                            "decline_reason": reason,
                            "reason_code": code,
                            "ended_by": by,
                            "responded_at": now,
                        },
                    )
                taken.append((Order.model_validate({**order.model_dump(), **updates}), order.status, event))
            if rdoc is not None:
                rider = RiderProfile.model_validate(rdoc)
                tx.update(f"rider_profiles/{rider_uid}", _without(rider, [o.id for o in orders]))
            return taken

        taken = await self.repos.store.run_transaction(fn)
        for i, (order, previous, event) in enumerate(taken):
            await self._stop_tracking(order.id, rider_uid)
            await self.orders.after_transition(order, previous, event, tell_customer=i == 0)
            await self.notifier.notify_restaurant(
                order.restaurant_id,
                "Another rider is coming",
                f"{event.metadata.get('rider_name') or 'The rider'} cannot collect order {order.short_code}. "
                "We are finding another one",
                {"order_id": order.id},
            )
            await self._on_record("rider_removed", order, who, reason, rider_id=rider_uid, by=by, code=code)
        if by in ("staff", "watch"):
            codes = ", ".join(o.short_code for o, _, _ in taken)
            await self.notifier.notify_user(
                rider_uid,
                "Delivery given to another rider",
                f"You do not need to collect order {codes} any more",
                {"order_id": taken[0][0].id},
                kind=Notice.JOB,
            )
        for order, _, _ in taken:
            await self.start(order.id)
        return [o for o, _, _ in taken]

    async def stop_rider(self, rider_uid: str, *, who: str, reason: str) -> list[Order]:
        """The rider may not work any more: their open offers go, and what they have not collected goes to another rider.
        Returns what they still carry; the team has to decide about it."""
        offers = await self.repos.assignments.find(
            where=[("rider_id", "==", rider_uid), ("status", "==", AssignmentStatus.OFFERED.value)]
        )
        for offer in offers:
            if await self._take_back(offer, reason):
                await self._restart(offer)
        orders = await self.orders.list_for_rider(rider_uid, list(ACTIVE_DELIVERY), limit=100)
        waiting = [o.id for o in orders if o.status == S.RIDER_ASSIGNED]
        if waiting:
            try:
                await self.take_off(rider_uid, waiting, by="staff", who=who, reason=reason)
            except InvalidTransition:  # collected, or given away, just now
                logger.info("orders moved on", extra={"extra_fields": {"rider_id": rider_uid}})
        carries = await self.orders.list_for_rider(rider_uid, [S.PICKED_UP, S.IN_TRANSIT], limit=100)
        if not carries:  # with a delivery in progress it goes when that delivery ends
            await self.repos.riders.update(rider_uid, NO_LOCATION)
        return carries

    async def _on_record(self, action: str, order: Order, who: str, reason: str | None, **facts: Any) -> None:
        """Who got the job, and who lost it and why. The order must move on also when this cannot be written now: its own
        history says the same."""
        try:
            await self.audit.record(
                actor_id=who,
                actor_roles=None,
                action=f"order.{action}",
                resource_type="order",
                resource_id=order.id,
                details={
                    "code": order.short_code,
                    "reason": reason,
                    **{k: v for k, v in facts.items() if v is not None},
                },
            )
        except Exception:
            logger.exception("audit row not written", extra={"extra_fields": {"order_id": order.id}})

    async def _end_job(self, order: Order, status: AssignmentStatus, reason: str | None = None) -> None:
        """The rider's work on this order is over: delivered, or called off. Events arrive at least once: a delivery that
        is over already does not count again."""

        async def fn(tx: Transaction) -> None:
            path = f"rider_profiles/{order.rider_id}"
            doc = await tx.get(path)
            job_path = f"delivery_assignments/{order.assignment_id}"
            job = await tx.get(job_path) if order.assignment_id else None
            first = job is None or job.get("status") == AssignmentStatus.ACCEPTED.value
            if job is not None and first:
                ended = {"status": status.value}
                if reason is not None:
                    ended.update(decline_reason=reason, ended_by="system")
                tx.update(job_path, ended)
            if doc is None:
                return
            rider = RiderProfile.model_validate(doc)
            changes = _without(rider, [order.id])
            if status == AssignmentStatus.COMPLETED and first:
                changes["completed_deliveries"] = rider.completed_deliveries + 1
            tx.update(path, changes)

        await self.repos.store.run_transaction(fn)
        await self._stop_tracking(order.id, order.rider_id)

    async def _stop_tracking(self, order_id: str, rider_uid: str | None) -> None:
        """This rider's session is over: stop showing where they are. The next rider's may have begun."""
        path = self.repos.tracking_path(order_id)
        gone = (
            "rider_location",
            "route_polyline",
            "target",
            "eta_minutes",
            "arrives_at",
            "phase",
            "near_since",
        )

        async def fn(tx: Transaction) -> None:
            doc = await tx.get(path)
            if doc is not None and doc.get("rider_id") in (None, rider_uid):
                tx.update(path, {**dict.fromkeys(gone), "active": False, "updated_at": utcnow()})

        await self.repos.store.run_transaction(fn)

    async def end_lost_jobs(self) -> int:
        """Riders who would count as busy for ever with an order that is over, because the event that ends their job was
        lost. Returns how many jobs were ended."""
        now = utcnow()
        jobs = await self.repos.assignments.find(
            where=[("status", "==", AssignmentStatus.ACCEPTED.value)], limit=2000
        )
        riders = await self.repos.riders.find(where=[("is_online", "==", True)], limit=1000)
        listed = {(r.uid, i) for r in riders for i in r.active_order_ids}
        orders = await self.repos.orders.get_many(
            sorted({job.order_id for job in jobs} | {i for _, i in listed})
        )

        def over(rider_uid: str, order: Order | None) -> bool:
            if order is None:
                return True
            has = order.rider_id == rider_uid and order.status in ACTIVE_DELIVERY
            return not has and now - order.updated_at > JOB_LOST_AFTER

        ended = 0
        for job in jobs:
            order = orders.get(job.order_id)
            if not over(job.rider_id, order):
                continue
            try:
                if order is None or (order.rider_id, order.assignment_id) != (job.rider_id, job.id):
                    await self.repos.assignments.update(
                        job.id, {"status": AssignmentStatus.CANCELLED.value, "ended_by": "system"}
                    )
                elif order.delivered_at is not None:
                    await self._end_job(order, AssignmentStatus.COMPLETED)
                else:
                    was = S.RIDER_ASSIGNED if order.picked_up_at is None else S.PICKED_UP
                    await self.on_order_called_off(
                        {"order_id": order.id, "from": was.value, "to": order.status.value}
                    )
                ended += 1
            except Exception:  # one odd job must not keep the others
                logger.exception("job not ended", extra={"extra_fields": {"assignment_id": job.id}})
        for uid in sorted({uid for uid, i in listed if over(uid, orders.get(i))}):
            ended += await self._forget_jobs(
                uid, [i for u, i in listed if u == uid and over(uid, orders.get(i))]
            )
        return ended

    async def _forget_jobs(self, rider_uid: str, order_ids: Sequence[str]) -> bool:
        """Off the rider's list, if they are still on it."""

        async def fn(tx: Transaction) -> bool:
            doc = await tx.get(f"rider_profiles/{rider_uid}")
            if doc is None:
                return False
            rider = RiderProfile.model_validate(doc)
            if not {*rider.active_order_ids} & {*order_ids}:
                return False
            tx.update(f"rider_profiles/{rider_uid}", _without(rider, order_ids))
            return True

        return await self.repos.store.run_transaction(fn)

    async def _withdraw_offers(self, order_id: str, *, look_again: bool = True) -> None:
        """The order was called off before any rider took it, or the team chose one: its open offer goes, and the rest of
        its trip (which waited for that offer) is offered again."""
        offers = await self.repos.assignments.find(
            where=[("order_id", "==", order_id), ("status", "==", AssignmentStatus.OFFERED.value)]
        )
        offers += [
            a
            for a in await self.repos.assignments.find(where=[("trip_order_ids", "array_contains", order_id)])
            if a.order_id != order_id and a.status == AssignmentStatus.OFFERED
        ]
        for offer in offers:
            if await self._take_back(offer, "order called off"):
                for other_id in dict.fromkeys([offer.order_id, *offer.trip_order_ids]) if look_again else ():
                    if other_id != order_id:
                        await self.start(other_id)

    async def on_order_called_off(self, payload: dict[str, Any]) -> None:
        """Cancelled or refunded before delivery, or put under review by staff on the way (a dispute): free the
        rider, who could otherwise take no more jobs, and tell them."""
        if payload.get("from") not in (S.RIDER_ASSIGNED.value, S.PICKED_UP.value, S.IN_TRANSIT.value):
            await self._withdraw_offers(str(payload["order_id"]))
            return
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order is None or not order.rider_id:
            return
        disputed = payload.get("to") == S.DISPUTED.value
        await self._end_job(
            order, AssignmentStatus.CANCELLED, "order under review" if disputed else "order called off"
        )
        if disputed:
            title = "Delivery stopped"
            body = f"Order {order.short_code} is being reviewed by support. Please contact support about what you are carrying."
        elif payload.get("from") == S.RIDER_ASSIGNED.value:
            title = "Delivery cancelled"
            body = f"Order {order.short_code} was cancelled. You do not need to collect it."
        else:
            title = "Delivery cancelled"
            body = f"Order {order.short_code} was cancelled. Please contact support if you collected it."
        await self.notifier.notify_user(
            order.rider_id,
            title,
            body,
            {"order_id": order.id},
            kind=Notice.JOB,
            once=f"{order.id}:{'stopped' if disputed else 'off'}:{order.rider_id}",
        )

    async def on_order_delivered(self, payload: dict[str, Any]) -> None:
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order and order.rider_id:
            await self._end_job(order, AssignmentStatus.COMPLETED)
            await self.sweep()  # the rider is free again: offer anything that is still waiting

    async def handle_offer_timeout(self, payload: dict[str, Any]) -> None:
        assignment = await self.repos.assignments.get(str(payload["assignment_id"]))
        if assignment is None or assignment.status != AssignmentStatus.OFFERED:
            return
        due = payload.get("due")
        if due and datetime.fromisoformat(str(due)) < assignment.expires_at:
            return  # the timer of another search at the same moment: this offer has its own
        if await self._close_offer(assignment.id, AssignmentStatus.EXPIRED):
            try:
                rider = await self.repos.riders.get(assignment.rider_id)
                # Told by a notice, which their phone may never have shown: not held against them, unless they had the
                # app open before the offer ended. (No position: they went offline, which only the app can do.)
                seen = rider.last_location_at if rider is not None else None
                unseen = (
                    assignment.by_notice
                    and seen is not None
                    and not assignment.offered_at <= seen <= assignment.expires_at
                )
                await self._count_offers(
                    assignment.rider_id, -1 if unseen else 0, answered=True, missed_offer_at=utcnow()
                )
                if unseen:
                    await self.repos.assignments.update(assignment.id, {"unseen": True})
            except Exception:  # only notes about the rider: the order must still find another one
                logger.exception("missed offer not noted", extra={"extra_fields": {"offer": assignment.id}})
            await self._restart(assignment)

    async def _restart(self, assignment: DeliveryAssignment) -> None:
        """An offer was closed without a rider: look again for its order and, for a trip offer, for every order of
        the trip. The others waited for this offer with no retry of their own, and its own order may be gone
        (cancelled while the offer was out); `start` makes one offer for the trip and skips the rest."""
        for order_id in dict.fromkeys([assignment.order_id, *assignment.trip_order_ids]):
            await self.start(order_id)

    async def retry(self, payload: dict[str, Any]) -> None:
        order_id = str(payload["order_id"])
        if due := payload.get("due"):
            order = await self.repos.orders.get(order_id)
            if order is None or order.dispatch_due_at != datetime.fromisoformat(str(due)):
                return  # another step has been planned since: two searches would make two offers for one job
        await self.start(order_id)

    async def sweep(self) -> int:
        """Offer jobs still waiting for a rider right away (a rider came online, became visible again or finished a
        delivery) instead of at the next retry, and carry on with searches that stopped. Returns how many offers were
        made."""
        for offer in await self.repos.assignments.find(
            where=[("status", "==", AssignmentStatus.OFFERED.value)], limit=1000
        ):
            if utcnow() - offer.expires_at > LOST_AFTER:  # its timer was lost: this ends it, and looks again
                await self.handle_offer_timeout({"assignment_id": offer.id})
        waiting = await self.repos.orders.find(
            where=[
                ("status", "in", sorted(s.value for s in DISPATCHABLE)),
                ("fulfillment", "==", Fulfillment.DELIVERY.value),
                ("rider_id", "==", None),
            ],
            limit=1000,
        )
        offers = 0
        for order in sorted(waiting, key=lambda o: o.created_at):
            # Between planned steps this is an extra look: it must not add steps or count as a round.
            stopped = utcnow() - (order.dispatch_due_at or order.updated_at) > LOST_AFTER
            try:
                offers += bool(await self.start(order.id, count_round=stopped))
            except Exception:  # one odd order must not keep the others waiting
                logger.exception("no rider looked for", extra={"extra_fields": {"order_id": order.id}})
        return offers

    async def shop_phone(self, restaurant_id: str) -> str | None:
        """The number a rider calls at a shop: the branch manager's, else the shop's, else its business's."""
        shop = await self.repos.restaurants.get(restaurant_id)
        if shop is None:
            return None
        if shop.manager_phone or shop.phone:
            return shop.manager_phone or shop.phone
        business = await self.repos.businesses.get(shop.business_id) if shop.business_id else None
        return business.phone if business else None

    async def rider_trips(self, principal: Principal) -> list[dict[str, Any]]:
        """The rider's work as planned trips (ADR-0031): the shops still to visit in the quickest order (measured
        road times when the server has them), then the customer, with each place's phone and what to collect."""
        profile = await self.rider_profile(principal)
        active = await self._active_deliveries(profile)
        if not active:
            return []
        cfg = await self.repos.get_pricing_config()
        ready_first = (await self.limits.get()).riders.pickup_needs_ready
        groups: dict[str, list[Order]] = {}
        for o in sorted(active, key=lambda o: o.created_at):
            groups.setdefault(o.trip_id or o.id, []).append(o)
        here = profile.last_location
        trips = []
        for trip_id, orders in groups.items():
            first = orders[0]
            dropoff = first.delivery_address.location if first.delivery_address else first.restaurant_location
            done = [o for o in orders if o.status != S.RIDER_ASSIGNED]
            todo = quickest_order(
                here,
                [o for o in orders if o.status == S.RIDER_ASSIGNED],
                dropoff,
                lambda o: o.restaurant_location,
                self._leg_cost,
            )
            stops: list[dict[str, Any]] = []
            for o in [*done, *todo]:
                stops.append(
                    {
                        "kind": "pickup",
                        "order_id": o.id,
                        "short_code": o.short_code,
                        "name": o.restaurant_name,
                        "vertical": o.vertical.value,
                        "address": o.restaurant_address,
                        "location": to_doc(o.restaurant_location),
                        "phone": await self.shop_phone(o.restaurant_id),
                        "items": [
                            {"name": ln.name, "quantity": ln.quantity, "options": ln.selection_labels}
                            for ln in o.lines
                        ],
                        "status": o.status.value,
                        "ready": o.ready_at is not None or not needs_ready(o),
                        "can_collect": may_collect(o, ready_first=ready_first),
                        "ready_by": ready_by(o),
                        "arrived": o.arrived_at_shop_at is not None,
                        "done": o.status != S.RIDER_ASSIGNED,
                    }
                )
            address = first.delivery_address
            stops.append(
                {
                    "kind": "dropoff",
                    "order_ids": [o.id for o in orders],
                    "name": first.customer_name,
                    "address": (", ".join(p for p in (address.line1, address.area) if p) or None)
                    if address
                    else None,
                    "location": to_doc(dropoff),
                    "phone": first.call_number
                    or (address.contact_phone if address else None)
                    or first.customer_phone,
                    "instructions": address.instructions if address else None,
                    "estate": address.estate if address else None,
                    "building": address.building if address else None,
                    "gate": address.gate if address else None,
                    "arrived": any(o.arrived_at_door_at is not None for o in orders),
                    "done": False,
                }
            )
            # How long each remaining leg takes, from where the rider is now (measured by Google when available).
            remaining = [s for s in stops if not s["done"]]
            total_km = total_min = 0.0
            source = "estimate"
            prev = here
            for stop in remaining:
                point = GeoPoint.model_validate(stop["location"])
                if prev is not None:
                    leg = (
                        await self.maps.live_route(profile.uid, prev, point, cfg)
                        if prev is here
                        else await self.maps.route(prev, point, cfg)
                    )
                    stop["leg_km"] = round(leg.distance_km, 1)
                    stop["leg_minutes"] = leg.duration_minutes
                    total_km += leg.distance_km
                    total_min += leg.duration_minutes
                    if leg.source != "estimate":
                        source = str(leg.source)
                prev = point
            trips.append(
                {
                    "trip_id": trip_id,
                    "order_ids": [o.id for o in orders],
                    "stops": stops,
                    "next_stop": next((i for i, s in enumerate(stops) if not s["done"]), len(stops) - 1),
                    "total_km": round(total_km, 1),
                    "total_minutes": round(total_min),
                    "route_source": source,
                    "navigation_url": navigation_url(
                        [GeoPoint.model_validate(s["location"]) for s in remaining],
                        vehicle=profile.vehicle.value,
                    ),
                    "payout_kobo": sum(o.settlement.rider_pay_kobo for o in orders),
                }
            )
        return trips

    async def offers_for(self, order: Order) -> list[dict[str, Any]]:
        """For the team: who was asked to bring this order, what they said and how it ended. The newest first."""
        made = await self.repos.assignments.find(where=[("order_id", "==", order.id)], limit=100)
        if order.trip_id:
            made += [
                a
                for a in await self.repos.assignments.find(
                    where=[("trip_order_ids", "array_contains", order.id)], limit=100
                )
                if a.order_id != order.id
            ]
        riders = await self.repos.riders.get_many([a.rider_id for a in made])
        return [
            {
                "id": a.id,
                "rider_id": a.rider_id,
                "rider_name": riders[a.rider_id].name if a.rider_id in riders else None,
                "status": a.status.value,
                "offered_at": a.offered_at,
                "responded_at": a.responded_at,
                "accepted_at": a.accepted_at,
                "distance_km": a.distance_to_restaurant_km,
                "reason": a.decline_reason,
                "by": a.ended_by,
            }
            for a in sorted(made, key=lambda a: a.offered_at, reverse=True)
        ]

    def _leg_cost(self, a: GeoPoint, b: GeoPoint) -> float:
        """Minutes for a leg by road estimate (to put a trip's stops in order)."""
        return haversine_km(a, b) * ROAD_FACTOR / AVG_KMH * 60


def _trips(orders: Iterable[Order]) -> list[list[Order]]:
    """What a rider has, by the customer it goes to."""
    trips: dict[str, list[Order]] = {}
    for order in orders:
        trips.setdefault(order.trip_id or order.id, []).append(order)
    return list(trips.values())


def _without(rider: RiderProfile, order_ids: Iterable[str]) -> dict[str, Any]:
    """Changes to a rider's record once these orders are no longer theirs."""
    gone = set(order_ids)
    remaining = [o for o in rider.active_order_ids if o not in gone]
    changes: dict[str, Any] = {"active_order_ids": remaining}
    if not remaining and rider.last_location is not None:
        # No delivery left: the exact position goes. An online rider keeps the coarse cell dispatch needs; one who
        # switched to offline on the way keeps nothing.
        if rider.is_online:
            cell = coarse_cell(rider.last_location)
            changes["last_location"] = to_doc(cell)
            changes["geohash"] = geohash_encode(cell.lat, cell.lng, COARSE_GEOHASH)
        else:
            changes.update(NO_LOCATION)
    return changes


def _job_for(rider: RiderProfile, order: Order, now: datetime) -> DeliveryAssignment:
    """The record of a job that a rider got without an offer of its own: chosen by the team, or one more shop of their
    trip."""
    away = haversine_km(rider.last_location, order.restaurant_location) if rider.last_location else None
    return DeliveryAssignment(
        id=uuid.uuid4().hex,
        order_id=order.id,
        trip_id=order.trip_id,
        rider_id=rider.uid,
        status=AssignmentStatus.ACCEPTED,
        attempt=0,
        score=0.0,
        distance_to_restaurant_km=None if away is None else round(away, 2),
        restaurant_name=order.restaurant_name,
        pickup=order.restaurant_location,
        dropoff_area=order.delivery_address.area if order.delivery_address else None,
        payout_kobo=order.settlement.rider_pay_kobo,
        offered_at=now,
        expires_at=now,
        responded_at=now,
        accepted_at=now,
    )
