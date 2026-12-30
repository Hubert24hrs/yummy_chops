"""The order watch (ADR-0040). It looks after every order on its way: tells the customer and the rider what they have to
know, calls another rider when the first one does not come, and keeps an alert for the team until its reason is gone or
somebody has dealt with it. The rules are in domain/watch.py.

An alert is a support ticket of the category "operations" with a fixed id, so there is one for each reason, whoever
notices it first. The sweep job looks at everything every few minutes; `check` looks at one order at a moment that
counts."""

from __future__ import annotations

import logging
import re
import uuid
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select

from ..domain.geo import haversine_km
from ..domain.hours import LAGOS
from ..domain.models import (
    AssignmentStatus,
    Order,
    RiderProfile,
    RiderStatus,
    SupportTicket,
    Vertical,
    WaybillStage,
)
from ..domain.money import format_naira
from ..domain.notices import Notice, Way
from ..domain.operations import OperationsConfig, RiderLimits, shop_lead_minutes
from ..domain.order_state import ActorType, OrderStatus
from ..domain.reliability import shops_fault, was_late
from ..domain.rider_reasons import SHOPS_FAULT, ReportKind, words_for
from ..domain.rider_record import how_many
from ..domain.times import is_late, is_overdue, leaves_for_shop
from ..domain.watch import (
    FINISHED_WITHIN,
    GROWS,
    MONEY_ENDS,
    MONEY_RULES,
    ON_THE_WAY,
    ORDER_RULES,
    REVIEW_TAKES,
    SENT_ON_WITHIN,
    TRIP_RULES,
    UNTIL_DECIDED,
    WAITING_FOR_RIDER,
    WATCHED,
    Priority,
    again_after,
    called,
    is_watched,
    order_findings,
    over_because,
    priority_after,
)
from ..domain.wording import clock, not_collected, on_day, still_at_hub, still_looking, you_may_cancel
from ..errors import InvalidTransition, NotFound, PermissionDenied
from ..ledger.audit import AuditLog
from ..ledger.db import Database
from ..ledger.tables import PaymentRecord, RefundRecord
from ..logging_setup import log_event
from ..payments.base import name_of
from ..repositories import Repositories, Transaction, to_doc
from ..security.rbac import Permission, Principal, require
from .arrivals import Arrivals
from .dispatch import DispatchService
from .limits import OperationsLimits
from .notices import Notifier
from .orders import OrderService, stopped

logger = logging.getLogger(__name__)
S = OrderStatus
ACTIVE = ("open", "in_progress", "escalated")
WATCH = "watch"  # who opened an alert that nobody opened
#: A rider who came this much closer than when they took the job is on the way.
STILL_FAR = 0.8
#: This close to a shop nobody is taken off: they are looking for the entrance, or for a place for the bike.
AROUND_THE_CORNER_KM = 0.5
#: A refund that the provider has not answered about in this time: nobody knows whether it was made.
REFUND_ANSWERS = timedelta(hours=1)
#: One that it is working on. That can take days; after this long a person looks at it.
REFUND_TAKES = timedelta(days=5)
#: One that finance has to agree to and has not decided about in this time: a customer waits for it.
REFUND_DECIDED = timedelta(days=1)
#: A finished order whose money is still not on the books after this long: trying again every few minutes does not help.
BOOKED_WITHIN = timedelta(hours=1)
NOT_BOOKED = "watch-books_differ-order-"
NOT_GIVEN_BACK = "watch-books_differ-left-"
#: The same report of a rider reaches the customer again after this long.
SAY_AGAIN = 300
RANK = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
#: What riders say about a shop is over once they have the order.
ABOUT_THE_SHOP = ("-shop_not_ready", "-shop_closed")
#: Alerts whose words follow what they are about while they are open. Others count minutes, and would change all the time.
WORDS_FOLLOW = ("rider_report", "refund_waiting", "books_differ", "waybill_late", "requests_waiting")


def utcnow() -> datetime:
    return datetime.now(UTC)


class AlertUpdate(BaseModel):
    status: Literal["in_progress", "resolved"] | None = None
    note: str | None = Field(default=None, max_length=500)


class IncidentInput(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    description: str = Field(min_length=3, max_length=1500)
    priority: Literal["normal", "high", "urgent"] = "normal"
    order_id: str | None = Field(default=None, max_length=64)


class OrderWatch:
    def __init__(
        self,
        repos: Repositories,
        db: Database,
        limits: OperationsLimits,
        orders: OrderService,
        dispatch: DispatchService,
        arrivals: Arrivals,
        notifier: Notifier,
        audit: AuditLog,
    ) -> None:
        self.repos = repos
        self.db = db
        self.limits = limits
        self.orders = orders
        self.dispatch = dispatch
        self.arrivals = arrivals
        self.notifier = notifier
        self.audit = audit

    # ============================================================================ looking
    async def run(self) -> dict[str, int]:
        """Everything, every few minutes."""
        open_now = {t.id: t for t in await self._open_alerts()}  # first: a timer may raise one while we look
        now, cfg = utcnow(), await self.limits.get()
        orders = await self.repos.orders.find(
            where=[("status", "in", [s.value for s in WATCHED])], limit=2000
        )
        orders += await self.repos.orders.find(
            where=[("vertical", "==", Vertical.WAYBILL.value), ("status", "==", S.PAID.value)], limit=2000
        )
        trips: dict[str, list[Order]] = {}
        for order in orders:
            trips.setdefault(order.trip_id or order.id, []).append(order)
        found: set[str] = set()
        news = 0
        for trip in trips.values():
            try:
                raised, opened = await self._look(trip, cfg, now)
            except Exception:  # one order that cannot be looked at must not hide the others
                logger.exception("order not watched", extra={"extra_fields": {"order_id": trip[0].id}})
                found |= _possible(trip)
                continue
            found |= raised
            news += opened
        left = _still_here(open_now.values())
        for raised, opened in (
            await self._reviews(now),
            await self._requests(now),
            await self._money(now),
            await self._not_booked(now),
            await self._stuck(now, left),
        ):
            found |= raised
            news += opened
        ended = 0
        still = {o.id: o for o in orders}
        for alert in open_now.values():
            if alert.id in found or not self._ends_by_itself(alert, still.get(alert.order_id or "")):
                continue
            ended += await self._end(alert.id, await self._why(alert))
        await self._time_goes_by(open_now.values(), now)
        return {"alerts_opened": news, "alerts_ended": ended}

    async def check(self, payload: dict[str, Any]) -> None:
        """Task handler: look at one order now."""
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order is None:
            return
        trip = [o for o in await self.orders.trip_orders(order) if is_watched(o)]
        found: set[str] = set()
        if trip:
            found, _ = await self._look(trip, await self.limits.get(), utcnow())
        for alert in (await self.repos.tickets.get_many(sorted(_possible(trip or [order])))).values():
            if alert.id not in found and alert.status in ACTIVE:
                await self._end(alert.id, await self._why(alert))

    async def _look(self, trip: list[Order], cfg: OperationsConfig, now: datetime) -> tuple[set[str], int]:
        """What is wrong with the orders of one trip: alerts, and what people are told. Returns the ids of the alerts that
        are right, and how many of them are new."""
        trip = sorted(trip, key=lambda o: (o.created_at, o.id))
        riders = await self.repos.riders.get_many(sorted({o.rider_id for o in trip if o.rider_id}))
        for rider in riders.values():
            if rider.status != RiderStatus.ACTIVE:
                await self._stop_at_last(rider)
                fresh = await self.repos.orders.get_many([o.id for o in trip])
                trip = [o for o in (fresh.get(o.id, o) for o in trip) if is_watched(o)]
        found: set[str] = set()
        rules: dict[str, set[str]] = {}
        opened = 0
        # Who stands at a shop of the trip waits for what is not ready there, and gets to the next one afterwards.
        there = [o for o in trip if o.status == S.RIDER_ASSIGNED and o.arrived_at_shop_at is not None]
        waits = {o.rider_id for o in there}
        for order in trip:
            rider = riders.get(order.rider_id or "")
            seen_at = rider.last_location_at if rider else None
            for f in order_findings(order, cfg, now, seen_at=seen_at):
                if f.rule == "rider_not_at_shop" and order.rider_id in waits:
                    continue
                rules.setdefault(order.id, set()).add(f.rule)
                alert_id = _alert_id(f.rule, order)
                if alert_id in found:
                    continue  # the same trouble with another order of the trip
                found.add(alert_id)
                opened += await self._raise(
                    alert_id,
                    f.rule,
                    f.title,
                    f.text,
                    since=f.since,
                    now=now,
                    order=order,
                    priority=f.priority,
                )
        gone: set[str | None] = set()  # taken off just now, with all that they had of the trip
        for order in trip:
            rider = riders.get(order.rider_id or "")
            if order.rider_id not in gone and await self._help(
                order, rules.get(order.id, set()), rider, trip, cfg, now
            ):
                gone.add(order.rider_id)
        # Where nobody's position says so, the arrival moves on with the clock (once for a trip).
        lost = {"prep_late", "no_rider", "rider_not_at_shop", "rider_silent", "delivery_late"}
        slow = next(
            (o for o in trip if rules.get(o.id, set()) & lost or is_late(o, now) or is_overdue(o, now)), None
        )
        if slow is not None:
            await self.arrivals.renew(slow)
        return found, opened

    async def _reviews(self, now: datetime) -> tuple[set[str], int]:
        """Orders that were stopped to be looked into, and about which nobody has decided."""
        found: set[str] = set()
        opened = 0
        for order in await self.repos.orders.find(where=[("status", "==", S.DISPUTED.value)], limit=500):
            since = order.updated_at + REVIEW_TAKES
            if now < since:
                continue
            alert_id = _alert_id("under_review", order)
            found.add(alert_id)
            opened += await self._raise(
                alert_id,
                "under_review",
                "An order waits for a decision",
                f"Order {order.short_code} is under review, and nobody has decided about it for hours. Refund the customer "
                "or complete the order on its page.",
                since=since,
                now=now,
                order=order,
                priority="high",
            )
        return found, opened

    async def _requests(self, now: datetime) -> tuple[set[str], int]:
        """People who asked us for help, and whose request went up: nobody answered or solved it in time, or whoever had it
        needs help with it. One alert for all of them (a rider's emergency has its own)."""
        waiting = [
            t
            for t in await self.repos.tickets.find(where=[("status", "==", "escalated")], limit=1000)
            if t.category != "operations" and not t.emergency
        ]
        if not waiting:
            return set(), 0
        oldest = min(waiting, key=lambda t: t.escalated_at or t.updated_at)
        many = f"{len(waiting)} requests need" if len(waiting) > 1 else "A request needs"
        name = f" {oldest.reference}" if oldest.reference else ""
        opened = await self._raise(
            alert_id := "watch-requests_waiting",
            "requests_waiting",
            "Requests wait for somebody senior",
            f"{many} somebody senior: not answered or solved in time, or passed on by one of us. "
            f"{'The oldest is' if len(waiting) > 1 else 'It is'}{name or ' on the Support page'}.",
            since=oldest.escalated_at or oldest.updated_at,
            newest=max(t.escalated_at or t.updated_at for t in waiting),
            now=now,
            priority="high",
        )
        return {alert_id}, int(opened)

    # ============================================================================ helping
    async def _help(
        self,
        order: Order,
        rules: set[str],
        rider: RiderProfile | None,
        trip: list[Order],
        cfg: OperationsConfig,
        now: datetime,
    ) -> bool:
        """People hear what they have to know. Whether the rider was taken off."""
        if "not_accepted" in rules and order.accept_by is not None:
            await self.notifier.notify_restaurant(
                order.restaurant_id,
                "An order is waiting for you",
                f"Please accept order {order.short_code} now, or say that you can't. Without an answer the customer "
                "gets the money back.",
                {"order_id": order.id},
                once=f"{order.id}:answer",
            )
        if order.search_since is not None and order.rider_id is None and order.status in WAITING_FOR_RIDER:
            if not order.is_leg:
                await self._no_rider(order, order.search_since, cfg, now)
        if "not_collected" in rules:
            await self.notifier.notify_user(
                order.customer_id,
                *not_collected(order),
                {"order_id": order.id, "status": order.status.value},
                kind=Notice.ORDER,
                once=f"{order.id}:collect",
            )
        w = order.waybill
        if "waybill_late" in rules and w is not None and w.stage == WaybillStage.READY_FOR_COLLECTION:
            await self.notifier.notify_user(
                order.customer_id,
                *still_at_hub(w),
                {"order_id": order.id, "status": order.status.value},
                kind=Notice.ORDER,
                once=f"{order.id}:hub",
            )
        if "rider_not_at_shop" in rules and rider is not None:
            if await self._not_at_shop(order, rider, trip, cfg, now):
                return True
        if "rider_silent" in rules and rider is not None:
            await self.notifier.notify_user(
                rider.uid,
                "We can't see where you are",
                f"Open Yummy Chops Rider, so that the customer of order {order.short_code} can follow you",
                {"order_id": order.id},
                kind=Notice.JOB,
                once=f"{order.assignment_id}:silent",
            )
        return False

    async def _no_rider(self, order: Order, since: datetime, cfg: OperationsConfig, now: datetime) -> None:
        """The customer hears that we are still looking, and later on that they may call it off. Each has its own time; when
        the second one comes first, that says it all."""
        job = f"{order.trip_id or order.id}:{order.rider_changes}"  # a mixed cart's customer hears it once
        data = {"order_id": order.id, "status": order.status.value}
        choose = now >= since + timedelta(minutes=cfg.delivery.no_rider_choice_minutes)
        if not choose and now < since + timedelta(minutes=cfg.riders.no_rider_minutes):
            return
        if not choose and (order.wait_told_at is None or order.wait_told_at < since):

            def told(o: Order) -> dict[str, Any] | None:
                return (
                    None
                    if o.rider_id or (o.wait_told_at and o.wait_told_at >= since)
                    else {"wait_told_at": now}
                )

            _, news = await self.orders.record(
                order.id, told, note="looking_for_rider_told", actor_type=ActorType.SYSTEM, actor_id=WATCH
            )
            if news:
                await self.notifier.notify_user(
                    order.customer_id, *still_looking(order), data, kind=Notice.ORDER, once=f"{job}:still"
                )
        if not choose or order.cancel_offered_at is not None:
            return

        def offered(o: Order) -> dict[str, Any] | None:
            if o.rider_id or o.cancel_offered_at is not None:
                return None
            return {"cancel_offered_at": now, "wait_told_at": max(o.wait_told_at or since, since)}

        _, news = await self.orders.record(
            order.id, offered, note="cancel_offered", actor_type=ActorType.SYSTEM, actor_id=WATCH
        )
        if news:
            await self.notifier.notify_user(
                order.customer_id,
                *you_may_cancel(order),
                data,
                kind=Notice.ORDER,
                once=f"{job}:choice",
                until=utcnow() + timedelta(minutes=15),
                also=(Way.SMS,),
            )

    async def _not_at_shop(
        self, order: Order, rider: RiderProfile, trip: list[Order], cfg: OperationsConfig, now: datetime
    ) -> bool:
        """The rider is asked. When they do not come any closer another one is called: then this is true. The team decides
        when we do not know where they are, or when they bring something else that we gave them."""
        place = "the pickup" if order.is_parcel else order.restaurant_name
        cooking = is_late(order, now)
        waits = (
            f"Order {order.short_code} should be ready at {place} any minute"
            if cooking
            else f"{place[0].upper()}{place[1:]} is waiting for you with order {order.short_code}"
        )
        await self.notifier.notify_user(
            rider.uid,
            "Are you on the way?",
            f"{waits}. If you can't collect it, give the job back in the app",
            {"order_id": order.id},
            kind=Notice.JOB,
            once=f"{order.assignment_id}:coming",
        )
        limits = cfg.riders
        since = leaves_for_shop(order, shop_lead_minutes(limits))
        if (
            not limits.release_automatically
            or cooking  # not ready, and nobody knows when it will be: another rider would only wait as well
            or now < since + timedelta(minutes=limits.to_shop_minutes + limits.release_after_minutes)
        ):
            return False
        theirs = [o for o in trip if o.rider_id == rider.uid]
        if not await self._stays_away(rider, theirs, limits, now):
            return False
        ids = [o.id for o in theirs]
        for other in await self.orders.list_for_rider(rider.uid, list(ON_THE_WAY), limit=100):
            if other.id not in ids and (
                other.picked_up_at is not None or other.arrived_at_shop_at is not None
            ):
                return False
        try:
            await self.dispatch.take_off(
                rider.uid,
                ids,
                by="watch",
                who=WATCH,
                reason="The rider did not come to the pickup",
                needed=ids,
            )
        except InvalidTransition:  # collected, or given away, just now
            logger.info("order moved on", extra={"extra_fields": {"order_id": order.id}})
            return False
        return True

    async def _stays_away(
        self, rider: RiderProfile, orders: Sequence[Order], limits: RiderLimits, now: datetime
    ) -> bool:
        """We see where they are, and they go to none of their shops. When we don't see them the team decides; and once a
        silent phone is heard again, the taps it has kept (also "Picked up") have some time to arrive."""
        if any(o.arrived_at_shop_at is not None or o.status != S.RIDER_ASSIGNED for o in orders):
            return False  # they were at a shop of this trip already
        seen, heard = rider.last_location_at, rider.heard_since
        fresh = timedelta(seconds=self.dispatch.cfg.max_location_age_seconds)
        if rider.last_location is None or seen is None or now - seen > fresh:
            return False
        if heard is None or now - heard < timedelta(minutes=limits.release_after_minutes):
            return False
        jobs = await self.repos.assignments.get_many([o.assignment_id for o in orders if o.assignment_id])
        for order in orders:
            job = jobs.get(order.assignment_id or "")
            was = job.distance_to_restaurant_km if job is not None else None
            away = haversine_km(rider.last_location, order.restaurant_location)
            if was is None or away <= AROUND_THE_CORNER_KM or away < STILL_FAR * was:
                return False
        return True

    # ============================================================================ riders say something
    async def report(
        self, principal: Principal, order_id: str, kind: ReportKind, note: str | None
    ) -> dict[str, str]:
        """A rider needs help with a delivery. The team sees it at once; the customer or the shop hears what they can do
        about it."""
        order = await self.orders.rider_order(principal, order_id)
        if order.status not in ON_THE_WAY:
            raise InvalidTransition("This delivery is over")
        now, collected = utcnow(), order.picked_up_at is not None
        words = words_for(kind, collected=collected, package=order.is_parcel, waybill=order.is_leg)
        rider = order.rider_name or "The rider"
        said = " ".join((note or "").split())[:500]
        text = f"{rider} has {called(order)}."
        alert_id = f"watch-rider_report-{order.id}-{kind}"
        await self._raise(
            alert_id,
            "rider_report",
            words.title,
            f"{text} They wrote: “{said}”" if said else text,
            since=now,
            now=now,
            order=order,
            priority="high",
        )
        if kind != "shop_not_ready" and not order.is_leg:
            await self.orders.record(
                order.id,
                lambda o: {},
                note="problem_reported",
                actor_type=ActorType.RIDER,
                actor_id=principal.uid,
                kind=kind,
            )
        fill = {"rider": rider, "code": order.short_code}
        at_the = (
            "door" if collected else "pickup"
        )  # nobody opens there, and later nobody here: that is other news
        again = f"{order.id}:{kind}:{at_the}:{int(now.timestamp()) // SAY_AGAIN}"
        if words.customer is not None:
            title, body = words.customer
            await self.notifier.notify_user(
                order.customer_id,
                title,
                body.format(**fill),
                {"order_id": order.id, "status": order.status.value},
                kind=Notice.ORDER,
                once=again,
            )
        if words.shop is not None:
            title, body = words.shop
            await self.notifier.notify_restaurant(
                order.restaurant_id, title, body.format(**fill), {"order_id": order.id}, once=f"{again}:shop"
            )
        return {"ticket_id": alert_id, "text": words.next_step}

    async def on_claim(self, payload: dict[str, Any]) -> None:
        """A rider says they collected or delivered an order that is not theirs any more, or that was stopped before we
        heard of it."""
        order = await self.repos.orders.get(str(payload["order_id"]))
        rider = await self.repos.riders.get(str(payload["rider_id"]))
        if order is None or rider is None:
            return
        did = str(payload.get("claims") or "collected")
        waybill = await self.repos.orders.get(order.leg_of) if order.leg_of else None
        what, over = f"order {order.short_code}", stopped(order)
        if waybill is not None and waybill.waybill is not None and (state := stopped(waybill)):
            what, over = f"waybill {waybill.waybill.tracking_code}", state
        if over is not None:
            title = "A rider has an order that was stopped"
            text = f"{rider.name} says they {did} {what}, which {over}. Call them and decide what happens with it."
            if did == "delivered" and order.rider_id == rider.uid:  # else nobody has looked at the code
                title = "A rider gave the right code for an order that was stopped"
                text = (
                    f"{rider.name} gave the delivery code of {what}, which {over}. Call them: the customer may have it "
                    "already."
                )
        elif order.rider_id == rider.uid:
            return
        else:
            title = "A rider has an order that is not theirs"
            has = f"now belongs to {order.rider_name}" if order.rider_id else "has no rider now"
            text = f"{rider.name} says they {did} {what}, which {has}. Call them."
        now = utcnow()
        await self._raise(
            f"watch-rider_report-{order.id}-claim-{rider.uid}",
            "rider_report",
            title,
            text,
            since=now,
            now=now,
            order=order,
            rider_id=rider.uid,
            priority="urgent" if did == "delivered" else "high",
            stays=True,  # they wait for our call, whatever becomes of the order
        )

    async def _stop_at_last(self, rider: RiderProfile) -> None:
        """Somebody who may not work (any more) still has an order: what follows from a suspension may have stopped half-way."""
        carries = await self.dispatch.stop_rider(rider.uid, who=WATCH, reason="The rider was suspended")
        known = await self.repos.tickets.get_many([f"watch-rider_suspended-{o.id}" for o in carries])
        await self.rider_stopped(rider, [o for o in carries if f"watch-rider_suspended-{o.id}" not in known])

    async def rider_stopped(self, rider: RiderProfile, orders: Sequence[Order]) -> None:
        """A rider was suspended with orders in their hands."""
        now = utcnow()
        for order in orders:
            await self._raise(
                f"watch-rider_suspended-{order.id}",
                "rider_suspended",
                "A suspended rider still has an order",
                f"{rider.name} was suspended while carrying {called(order)}. Call them and decide what happens with it.",
                since=now,
                now=now,
                order=order,
                priority="high",
            )

    # ============================================================================ what happens again and again
    async def on_called_off(self, payload: dict[str, Any]) -> None:
        """A shop said no, or did not answer: how often today?"""
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order is None or not shops_fault(order):
            return
        now = utcnow()
        limit = (await self.limits.get()).shops.rejections_per_day
        recent = await self.repos.orders.find(
            where=[
                ("restaurant_id", "==", order.restaurant_id),
                ("created_at", ">=", now - timedelta(days=1)),
            ],
            order_by=[("created_at", "desc")],
            limit=500,
        )
        times = sum(1 for o in recent if shops_fault(o))
        if times >= limit:
            day = now.astimezone(LAGOS).date().isoformat()
            await self._raise(
                f"watch-shop_rejections-{order.restaurant_id}-{day}",
                "shop_rejections",
                "A shop turns orders down",
                f"{order.restaurant_name} did not take {times} orders in the last 24 hours. Ask them what is wrong. "
                "Operations can pause the shop.",
                since=now,
                now=now,
                restaurant_id=order.restaurant_id,
            )

    async def on_completed(self, payload: dict[str, Any]) -> None:
        """An order is done. Was the shop late with it, and how often this week?"""
        order = await self.repos.orders.get(str(payload["order_id"]))
        cfg = await self.limits.get()
        late_by = timedelta(minutes=cfg.shops.prep_late_minutes)
        if order is None or not was_late(order, late_by):
            return
        now = utcnow()
        recent = await self.repos.orders.find(
            where=[
                ("restaurant_id", "==", order.restaurant_id),
                ("created_at", ">=", now - timedelta(days=7)),
            ],
            order_by=[("created_at", "desc")],
            limit=2000,
        )
        times = sum(1 for o in recent if was_late(o, late_by))
        if times >= cfg.shops.late_orders_per_week:
            await self._raise(
                f"watch-shop_delays-{order.restaurant_id}-{_week(now)}",
                "shop_delays",
                "A shop is often late",
                f"{order.restaurant_name} had {times} orders ready much later than promised in the last 7 days.",
                since=now,
                now=now,
                restaurant_id=order.restaurant_id,
            )

    async def on_rider_gone(self, payload: dict[str, Any]) -> None:
        """An order lost its rider: how often did this rider not bring what they took?"""
        facts = payload.get("metadata") or {}
        uid = facts.get("unassigned_rider")
        if not uid or facts.get("by") not in ("rider", WATCH):
            return
        now = utcnow()
        limit = (await self.limits.get()).riders.dropped_jobs_per_week
        gone = await self.repos.assignments.find(
            where=[("rider_id", "==", uid), ("status", "==", AssignmentStatus.CANCELLED.value)], limit=500
        )
        week = now - timedelta(days=7)
        jobs = how_many(
            a
            for a in gone
            if a.ended_by in ("rider", WATCH)
            and a.reason_code not in SHOPS_FAULT
            and (a.responded_at or a.offered_at) >= week
        )
        if jobs >= limit:
            name = facts.get("rider_name") or "A rider"
            await self._raise(
                f"watch-rider_drops-{uid}-{_week(now)}",
                "rider_drops",
                "A rider often gives jobs back",
                f"{name} took {jobs} deliveries in the last 7 days and did not bring them.",
                since=now,
                now=now,
                rider_id=str(uid),
            )

    # ============================================================================ money
    async def _money(self, now: datetime) -> tuple[set[str], int]:
        """Refunds that need a person, and payments that do not fit."""
        found: set[str] = set()
        opened = 0
        sent = func.coalesce(RefundRecord.sent_at, RefundRecord.decided_at, RefundRecord.created_at)
        agreed = func.coalesce(RefundRecord.decided_at, RefundRecord.created_at)
        unanswered = and_(RefundRecord.provider_refund_id.is_(None), sent < now - REFUND_ANSWERS)
        async with self.db.session() as s:
            refunds = (
                await s.scalars(
                    select(RefundRecord)
                    .where(
                        or_(
                            RefundRecord.status.in_(("failed", "needs_attention")),
                            and_(
                                RefundRecord.status == "processing",
                                or_(unanswered, sent < now - REFUND_TAKES),
                            ),
                            and_(RefundRecord.status == "approved", agreed < now - REFUND_ANSWERS),
                            and_(
                                RefundRecord.status == "requested",
                                RefundRecord.created_at < now - REFUND_DECIDED,
                            ),
                        )
                    )
                    .order_by(RefundRecord.created_at)
                    .limit(1000)
                )
            ).all()
            payments = (
                await s.scalars(select(PaymentRecord).where(PaymentRecord.status == "flagged").limit(500))
            ).all()
        orders = await self.repos.orders.get_many(
            [r.order_id for r in refunds] + [p.order_id for p in payments if p.order_id]
        )
        for r in refunds:
            order = orders.get(r.order_id)
            which = (
                f"order {order.short_code}"
                if order
                else "an order"
                if r.order_id
                else "a payment without an order"
            )
            needs, since = _refund_needs(r)
            alert_id = f"watch-refund_waiting-{r.id}"
            found.add(alert_id)
            opened += await self._raise(
                alert_id,
                "refund_waiting",
                "A refund is waiting",
                f"The refund of {format_naira(r.amount_kobo)} for {which} {needs}.",
                since=since,
                now=now,
                order=order,
            )
        for p in payments:
            order = orders.get(p.order_id or "")
            alert_id = f"watch-payment_check-{p.id}"
            found.add(alert_id)
            came = f" {format_naira(p.received_kobo)} arrived." if p.received_kobo is not None else ""
            opened += await self._raise(
                alert_id,
                "payment_check",
                "A payment does not fit",
                f"{format_naira(p.amount_kobo)} was to be paid{f' for order {order.short_code}' if order else ''}, and "
                f"the payment {p.reference} is not that.{came} Decide about it on the Payments page.",
                since=p.updated_at,
                now=now,
                order=order,
            )
        return found, opened

    async def _not_booked(self, now: datetime) -> tuple[set[str], int]:
        """Finished orders that the books refuse: the shop and the rider see nothing of their money, and nobody would tell."""
        found: set[str] = set()
        opened = 0
        for order in await self.orders.unsettled_completed(BOOKED_WITHIN):
            assert order.completed_at is not None
            found.add(alert_id := f"{NOT_BOOKED}{order.id}")
            opened += await self._raise(
                alert_id,
                "books_differ",
                "A finished order is not on the books",
                f"Order {order.short_code} is finished, but what the shop and the rider earned with it is not on the books. "
                "The server tries again every few minutes, and something is in its way: look at the payments and refunds on "
                "the order's page.",
                since=order.completed_at + BOOKED_WITHIN,
                now=now,
                order=order,
                priority="high",
            )
        return found, opened

    async def _stuck(self, now: datetime, left: Iterable[str]) -> tuple[set[str], int]:
        """Steps that the server takes by itself and has tried again and again: whoever waits for them would wait for ever, and
        only the log would say so. `left`: orders whose money was still here the last time."""
        found: set[str] = set()
        opened = 0
        again = "The server tries again every few minutes, and something is in its way."

        async def tell(
            alert_id: str, rule: str, title: str, text: str, order: Order, since: datetime
        ) -> None:
            nonlocal opened
            found.add(alert_id)
            opened += await self._raise(
                alert_id, rule, title, text, since=since, now=now, order=order, priority="high"
            )

        for order, due in await self.orders.not_sent_on(SENT_ON_WITHIN):
            what, where = (
                ("package", "no rider is looked for yet")
                if order.is_parcel
                else ("order", f"{order.restaurant_name} does not have it yet")
            )
            await tell(
                f"watch-stuck-{order.id}",
                "stuck",
                f"A paid {what} does not go on",
                f"{what.capitalize()} {order.short_code} was paid, and {where}. {again} Call the customer. If it takes too "
                "long, cancel it on its page: they get everything back.",
                order,
                due + SENT_ON_WITHIN,
            )
        for order in await self.repos.orders.find(where=[("status", "==", S.DELIVERED.value)], limit=500):
            # Not from `delivered_at`: a phone without a connection says later when that was.
            since = order.updated_at + FINISHED_WITHIN
            if now >= since:
                await tell(
                    f"watch-stuck-{order.id}",
                    "stuck",
                    "A delivered order is not finished",
                    f"Order {order.short_code} was delivered, but it is not finished: nobody is paid for it yet, and its rider "
                    f"may not get another one. {again}{'' if order.is_leg else ' Try to complete it on its page.'}",
                    order,
                    since,
                )
        for order in await self.orders.refunds_stuck(BOOKED_WITHIN):
            await tell(
                f"{NOT_BOOKED}{order.id}",
                "books_differ",
                "A refund does not go on",
                f"The customer of order {order.short_code} waits for a refund, and it is not on record, or not all of it, or the "
                f"order does not know that it is over. {again} Look at the refunds on the order's page.",
                order,
                order.updated_at + BOOKED_WITHIN,
            )
        for order, kobo, since in await self.orders.money_left(BOOKED_WITHIN, left):
            which = ", which was called off" if order.status == S.CANCELLED else " a second time"
            await tell(
                f"{NOT_GIVEN_BACK}{order.id}",
                "books_differ",
                "Money was not given back",
                f"{format_naira(kobo)} was paid for order {order.short_code}{which}, and no refund is on record. {again} Look "
                "at the payments on the order's page.",
                order,
                since + BOOKED_WITHIN,
            )
        return found, opened

    async def money_still_here(self) -> list[str]:
        """Orders whose money could not be given back so far. The alert says that the server goes on trying, and it does."""
        return _still_here(await self._open_alerts())

    async def provider_asked(self, *, answered: int, unanswered: int) -> None:
        """Every few minutes we ask how open payments went. When no answer comes, customers who have paid wait for an order
        that does not go on, and nobody knows why."""
        if unanswered and not answered:
            await self.books_differ(
                "provider",
                "We asked how payments went and got no answer. Until it answers again, orders may be paid and not go on. Look "
                "at the provider's status page, and whether it still takes our key.",
                title="The payment provider does not answer",
            )
        elif answered:
            await self._end("watch-books_differ-provider", "the payment provider answers again")

    async def on_disputed(self, payload: dict[str, Any]) -> None:
        """A customer asked their bank for the money back. The bank wants an answer in time, given on the provider's pages."""
        now, state, known = utcnow(), str(payload["state"]), payload.get("payment_id")
        alert_id = f"watch-chargeback-{known or payload['reference']}"
        money = format_naira(int(payload["amount_kobo"])) if payload.get("amount_kobo") else "the money"
        if state == "closed":
            back = payload.get("taken_back")
            await self._end(
                alert_id, f"the bank gave {money} to the customer" if back else "the money stays with us"
            )
            if back:  # the provider can have told us of the money before it told us of the bank
                unknown = f"watch-books_differ-refund-{payload['reference']}-{payload['amount_kobo']}"
                await self._end(unknown[:120], "it is what the customer's bank took back")
            return
        order = await self.repos.orders.get(str(payload["order_id"])) if payload.get("order_id") else None
        by = payload.get("answer_by")
        until = f" Answer by {clock(_when(by))} {on_day(_when(by))}." if by else ""
        if payload.get("payment_purpose") == "plus":
            how = "with the day they joined Yummy Chops Plus and the orders they saved money on"
        elif known:
            how = "with what the order's page says about the delivery"
        else:
            how = "and look up there what it was for: this payment is not on our books"
        await self._raise(
            alert_id,
            "chargeback",
            "A customer's bank wants the money back",
            f"The payment {payload['reference']}{f' for order {order.short_code}' if order else ''} is disputed: "
            f"{money}.{until} Answer on the payment provider's Disputes page, {how}.",
            since=now,
            now=now,
            order=order,
            priority="urgent",
        )

    async def on_doubled_refund(self, payload: dict[str, Any]) -> None:
        """We refunded a payment, and the customer's bank took it back as well."""
        numbers = ", ".join(payload.get("provider_refund_ids") or ())
        await self.books_differ(
            f"doubled-{payload['refund_id']}",
            f"{format_naira(int(payload['amount_kobo']))} went back twice of the payment {payload['reference']}: from us, "
            "and from the customer's bank. The books have it as our loss. Write to the payment provider"
            f"{f' with the number of our refund ({numbers})' if numbers else ''}: a bank must not take what was refunded.",
            title="Money went back twice",
        )

    async def on_unmatched_refund(self, payload: dict[str, Any]) -> None:
        """The provider paid a refund that is not on our books: somebody made it on the provider's own pages."""
        amount, by = payload.get("amount_kobo"), payload.get("by")
        money = format_naira(int(amount)) if amount else "money"
        text = (
            f"The payment provider refunded {money} of the payment {payload['reference']}, and we know nothing about it. "
            "To put it on the books, ask for the same refund on the order's page; whoever approves it gives its number at the "
            "provider, and nothing is sent a second time. Please refund on our own pages only."
        )
        if payload.get("payment_purpose") == "plus":
            text = (
                f"The payment provider refunded {money} of the payment {payload['reference']}, and we know nothing about it. "
                'It paid for Yummy Chops Plus. To put it on the books, choose "Give it back" at this payment on the Payments '
                "page, with the same amount; whoever approves it gives its number at the provider, and nothing is sent a "
                "second time. Please refund on our own pages only."
            )
        if payload.get("flagged"):  # one that did not fit, and never was on the books
            text = (
                f"The payment provider refunded {money} of the payment {payload['reference']}, which did not fit. Choose "
                '"Give it back" on the Payments page as well: that closes it, and nothing is sent a second time. Please '
                "refund on our own pages only."
            )
        if by:
            text = (
                f"{by[0].upper()}{by[1:]} took {money} of the payment {payload['reference']} back, and on our books it was "
                "never paid. Look it up on the payment provider's pages: both are missing on the books."
            )
        await self.books_differ(f"refund-{payload['reference']}-{amount}", text)

    async def on_unread(self, payload: dict[str, Any]) -> None:
        """A payment provider sent a message of a kind that we don't read. It can be the one that has to be answered in time."""
        there, reference = name_of(str(payload["provider"])), payload.get("reference")
        about = f" about the payment {reference}" if reference else ""
        await self.books_differ(
            f"unread-{re.sub(r'[^A-Za-z0-9.-]+', '-', str(payload['key']))}",
            f"{there} sent us \"{payload['event']}\"{about}, and we don't read messages of this kind. Look it up on {there}'s "
            "own pages: it can be that a customer's bank wants the money back and waits for an answer, or that money went back "
            "which is still on our books.",
            title=f"{there} tells us something that we don't read",
        )

    async def on_paid_again(self, payload: dict[str, Any]) -> None:
        """The same payment page brought money a second time."""
        there = name_of(str(payload["provider"]))
        await self.books_differ(
            f"again-{payload['reference']}-{payload['number']}",
            f"{there} tells of a second payment for {payload['reference']}, with the number {payload['number']}. Our books "
            f"have the first one only ({payload['known']}). If the second one is there on {there}'s own pages, give it back "
            "there: it is not on our books.",
            title="A customer paid twice",
        )

    async def books_agree(
        self, day: str, why: str = "the day was checked again, and everything matches"
    ) -> bool:
        """A day was checked again, and is in order now."""
        return await self._end(f"watch-books_differ-{day}"[:120], why)

    async def books_differ(
        self, what: str, text: str, *, title: str = "The books don't match the payment provider"
    ) -> bool:
        now = utcnow()
        return await self._raise(
            f"watch-books_differ-{what}"[:120],
            "books_differ",
            title,
            text,
            since=now,
            now=now,
            priority="high",
        )

    # ============================================================================ alerts
    async def _open_alerts(self) -> list[SupportTicket]:
        return await self.repos.tickets.find(
            where=[("category", "==", "operations"), ("status", "in", list(ACTIVE))], limit=1000
        )

    async def _raise(
        self,
        alert_id: str,
        rule: str,
        title: str,
        text: str,
        *,
        since: datetime,
        now: datetime,
        order: Order | None = None,
        restaurant_id: str | None = None,
        rider_id: str | None = None,
        priority: Priority | None = None,
        stays: bool = False,
        newest: datetime | None = None,
    ) -> bool:
        """Open the alert, or open it again when it comes back later on. Whether it is news. One that somebody has solved
        stays solved while its reason is still the same one, but not for ever (`again_after`). `stays`: until somebody
        closes it, although its order is over. `newest`: of an alert for several people, when the last of them came. One
        more of them stands out again, also when somebody is on the alert or has solved it."""
        level = priority or priority_after(now - since)
        facts: dict[str, Any] = {"since": since.isoformat(), **({"stays": True} if stays else {})}
        facts |= {"newest": newest.isoformat()} if newest else {}
        path = self.repos.tickets.path(alert_id)
        shop = restaurant_id or (order.restaurant_id if order and not order.is_parcel else None)
        rider = rider_id or (order.rider_id if order else None)
        about = {"order_id": order.id if order else None, "restaurant_id": shop, "rider_id": rider}

        async def fn(tx: Transaction) -> bool:
            doc = await tx.get(path)
            if doc is None:
                alert = SupportTicket(
                    id=alert_id,
                    opened_by=WATCH,
                    order_id=order.id if order else None,
                    category="operations",
                    title=title,
                    description=text,
                    priority=level,
                    rule=rule,
                    restaurant_id=shop,
                    rider_id=rider,
                    facts=facts,
                    created_at=now,
                    updated_at=now,
                )
                tx.create(path, to_doc(alert))
                return True
            alert = self.repos.tickets.parse(doc)
            # Of a trip: the order that it was about is over, and the same is true of the next one.
            next_one = order is not None and alert.order_id != order.id
            known = alert.facts.get("newest") or alert.facts.get("since")
            before = datetime.fromisoformat(known) if known else None
            more = newest is not None and before is not None and newest > before
            if alert.status in ACTIVE and not (more and alert.status != "open"):
                same = (alert.title, alert.rider_id) == (title, rider)
                if rule == "rider_report" and same and alert.description.startswith(text):
                    return False  # the same once more, without what they wrote the first time
                if rule in WORDS_FOLLOW and (not same or alert.description != text or more):
                    says = {**about, "title": title, "description": text, "facts": {**alert.facts, **facts}}
                    says["priority"] = min(alert.priority, level, key=RANK.__getitem__)  # never less urgent
                    if rule == "rider_report":  # what was said before stays, and so does how long they wait
                        said = {"at": alert.updated_at, "by": WATCH, "text": alert.description}
                        says |= {"notes": [*alert.notes, said], "facts": {**facts, **alert.facts}}
                    tx.update(path, to_doc({**says, "updated_at": now}))
                elif next_one or (order is not None and alert.rider_id != rider):  # another rider has it now
                    tx.update(path, {**about, "description": text, "updated_at": now})
                return False
            unchanged = before is not None and (newest or since) <= before and not next_one
            closed = _when(alert.notes[-1]["at"]) if alert.notes else alert.updated_at
            if unchanged and now - closed < again_after(rule):
                return False
            why = "One more waits" if more else "It is still so" if unchanged else "It came back"
            again = {"at": now, "by": WATCH, "text": why}
            changes = {
                **about,
                "status": "open",
                "title": title,
                "description": text,
                "priority": level,
                "facts": {**alert.facts, **facts},
                "notes": [*alert.notes, again],
                "resolution": None,
                "assigned_to": None,
                "assigned_name": None,
                "created_at": now,
                "updated_at": now,
            }
            tx.update(path, to_doc(changes))
            return True

        news = await self.repos.store.run_transaction(fn)
        if news:
            severity = logging.CRITICAL if level == "urgent" else logging.WARNING
            log_event(logger, "order alert", severity, alert=alert_id, rule=rule, priority=level)
        return news

    async def _end(self, alert_id: str, why: str) -> bool:
        """Its reason is gone."""
        path = self.repos.tickets.path(alert_id)
        now = utcnow()

        async def fn(tx: Transaction) -> bool:
            doc = await tx.get(path)
            if doc is None or doc.get("status") not in ACTIVE:
                return False
            text = f"Ended by itself: {why}"
            notes = [*(doc.get("notes") or []), {"at": now, "by": WATCH, "text": text}]
            tx.update(path, {"status": "resolved", "resolution": text, "notes": notes, "updated_at": now})
            return True

        return await self.repos.store.run_transaction(fn)

    def _ends_by_itself(self, alert: SupportTicket, order: Order | None) -> bool:
        """Alerts about an order or about money end with their reason; what a rider said, when the `order` is over (None),
        or collected when it was about the shop. The others are for the team to close, and so is an order that is over and
        still with a rider."""
        rule = alert.rule or ""
        if alert.facts.get("stays"):
            return False
        if rule in ORDER_RULES or rule in MONEY_ENDS or rule in UNTIL_DECIDED:
            return True
        if rule == "stuck" or alert.id.startswith((NOT_BOOKED, NOT_GIVEN_BACK)):
            return True
        if rule == "rider_report" and order is not None and alert.id.endswith(ABOUT_THE_SHOP):
            return order.picked_up_at is not None
        return rule in ("rider_report", "rider_suspended") and order is None

    async def _why(self, alert: SupportTicket) -> str:
        if alert.rule in MONEY_RULES or alert.rule in UNTIL_DECIDED:
            return "it has been dealt with"
        order = await self.repos.orders.get(alert.order_id) if alert.order_id else None
        return over_because(alert.rule or "", order) if order else "the order is gone"

    async def _time_goes_by(self, alerts: Iterable[SupportTicket], now: datetime) -> None:
        """What nobody looks after gets more urgent, and stands out again when somebody took it and left it."""
        for alert in alerts:
            if _by_now(alert, now) is not None:
                await self._press(alert.id, now)

    async def _press(self, alert_id: str, now: datetime) -> None:
        """One alert, as it is now. An urgent one also writes the log line that an alarm in Cloud Monitoring can listen
        for."""
        path = self.repos.tickets.path(alert_id)

        async def fn(tx: Transaction) -> tuple[SupportTicket, dict[str, Any]] | None:
            doc = await tx.get(path)
            alert = self.repos.tickets.parse(doc) if doc else None
            changes = _by_now(alert, now) if alert else None
            if alert is None or changes is None:
                return None
            tx.update(path, to_doc(changes))
            return alert, changes

        if done := await self.repos.store.run_transaction(fn):
            alert, changes = done
            level = changes["priority"]
            if level == "urgent" or "status" in changes:
                severity = logging.CRITICAL if level == "urgent" else logging.WARNING
                log_event(logger, "order alert", severity, alert=alert_id, rule=alert.rule, priority=level)

    # ============================================================================ the team
    def _may(self, principal: Principal, rule: str | None) -> bool:
        needed = Permission.PAYMENTS_READ if rule in MONEY_RULES else Permission.SUPPORT_MANAGE
        return principal.can(needed)

    def _has_alerts(self, principal: Principal) -> None:
        """The help desk has them, and finance those about money."""
        if not principal.can(Permission.PAYMENTS_READ):
            require(principal, Permission.SUPPORT_MANAGE)

    async def alerts(self, principal: Principal) -> dict[str, Any]:
        """What needs somebody now, the most urgent first."""
        self._has_alerts(principal)
        mine = [a for a in await self._open_alerts() if self._may(principal, a.rule)]
        mine.sort(key=lambda a: (RANK[a.priority], a.created_at))
        counts = Counter(a.priority for a in mine)
        return {
            "items": await self.views(mine),
            "counts": {level: counts.get(level, 0) for level in ("normal", "high", "urgent")},
        }

    async def views(self, alerts: Sequence[SupportTicket]) -> list[dict[str, Any]]:
        now = utcnow()
        orders = await self.repos.orders.get_many([a.order_id for a in alerts if a.order_id])
        shops = await self.repos.restaurants.get_many([a.restaurant_id for a in alerts if a.restaurant_id])
        riders = await self.repos.riders.get_many([a.rider_id for a in alerts if a.rider_id])
        views = []
        for a in alerts:
            order = orders.get(a.order_id or "")
            shop, rider = shops.get(a.restaurant_id or ""), riders.get(a.rider_id or "")
            since = datetime.fromisoformat(a.facts["since"]) if "since" in a.facts else a.created_at
            views.append(
                {
                    "id": a.id,
                    "rule": a.rule,
                    "title": a.title or "",
                    "text": a.description,
                    "priority": a.priority,
                    "status": a.status,
                    "minutes": max(0, int((now - since).total_seconds() // 60)),
                    "created_at": a.created_at,
                    "order_id": a.order_id,
                    "order_code": order.short_code if order else None,
                    "shop": {"id": shop.id, "name": shop.name, "phone": shop.manager_phone or shop.phone}
                    if shop
                    else None,
                    "rider": {"id": rider.uid, "name": rider.name, "phone": rider.phone} if rider else None,
                    "assigned_name": a.assigned_name,
                    "resolution": a.resolution,
                    "notes": a.notes,
                }
            )
        return views

    async def for_order(self, principal: Principal, order_id: str) -> list[dict[str, Any]]:
        """Every alert there was about an order, the newest first."""
        about = await self.repos.tickets.find(where=[("order_id", "==", order_id)], limit=100)
        about = [a for a in about if a.category == "operations" and self._may(principal, a.rule)]
        return await self.views(sorted(about, key=lambda a: a.created_at, reverse=True))

    async def update(self, principal: Principal, alert_id: str, data: AlertUpdate) -> dict[str, Any]:
        """Somebody of the team is on it, has solved it, or writes something down."""
        self._has_alerts(principal)
        alert = await self.repos.tickets.get(alert_id)
        if alert is None or alert.category != "operations":
            raise NotFound("Alert not found")
        if not self._may(principal, alert.rule):
            raise PermissionDenied("You do not have permission to perform this action")
        name, now = principal.name or "Our team", utcnow()
        path = self.repos.tickets.path(alert_id)
        said = (data.note or "").strip()

        async def fn(tx: Transaction) -> None:
            doc = await tx.get(path)
            current = self.repos.tickets.parse(doc or {})
            if current.status not in ACTIVE and data.status is not None:
                raise InvalidTransition("This alert is closed already")
            changes: dict[str, Any] = {"updated_at": now}
            if data.status == "in_progress":
                changes |= {"status": "in_progress", "assigned_to": principal.uid, "assigned_name": name}
            if data.status == "resolved":
                changes |= {"status": "resolved", "resolution": said or f"Solved by {name}"}
            did = {"in_progress": "I'm on it", "resolved": "Solved"}.get(data.status or "")
            text = ". ".join(x for x in (did, said) if x)
            if text:
                changes["notes"] = [*current.notes, {"at": now, "by": name, "text": text}]
            tx.update(path, to_doc(changes))

        await self.repos.store.run_transaction(fn)
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action=f"alert.{data.status or 'noted'}",
            resource_type="alert",
            resource_id=alert_id,
            details={"rule": alert.rule, "order_id": alert.order_id, "note": said or None},
        )
        updated = await self.repos.tickets.get(alert_id)
        assert updated is not None
        return (await self.views([updated]))[0]

    async def open_incident(self, principal: Principal, data: IncidentInput) -> dict[str, Any]:
        """Something the watch cannot see: a storm, a road that is closed, a shop on fire."""
        require(principal, Permission.SUPPORT_MANAGE)
        order = await self.orders.get(data.order_id) if data.order_id else None
        now = utcnow()
        incident = SupportTicket(
            id=f"watch-manual-{uuid.uuid4().hex}",
            opened_by=principal.uid,
            order_id=order.id if order else None,
            category="operations",
            title=data.title.strip(),
            description=data.description.strip(),
            priority=data.priority,
            rule="manual",
            restaurant_id=order.restaurant_id if order and not order.is_parcel else None,
            rider_id=order.rider_id if order else None,
            facts={"since": now.isoformat()},
            created_at=now,
            updated_at=now,
        )
        await self.repos.tickets.create(incident)
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="alert.opened",
            resource_type="alert",
            resource_id=incident.id,
            details={"title": incident.title, "order_id": incident.order_id, "priority": incident.priority},
        )
        return (await self.views([incident]))[0]


def _refund_needs(refund: RefundRecord) -> tuple[str, datetime]:
    """What has to happen with a refund that waits, and since when."""
    agreed = refund.decided_at or refund.created_at
    sent = refund.sent_at or agreed
    match refund.status:
        case "requested":
            return (
                "has waited for a decision for more than a day. Decide about it on the Refunds page",
                refund.created_at + REFUND_DECIDED,
            )
        case "approved":
            return (
                "was agreed to more than an hour ago, and has not been sent. The server keeps trying: have its errors looked "
                "at",
                agreed + REFUND_ANSWERS,
            )
        case "failed":
            return "could not be paid out. Try it again on the Refunds page", refund.stopped_at or agreed
        case "needs_attention":
            return (
                "waits for the customer's bank details. When they tell you their account, enter it on the Refunds page",
                refund.stopped_at or agreed,
            )
    if refund.provider_refund_id is None:
        return (
            "was sent more than an hour ago, and the payment provider has not said whether it was made. Look on the "
            "provider's own pages, and say on the Refunds page what you found",
            sent + REFUND_ANSWERS,
        )
    return (
        f"has been with the payment provider for more than {REFUND_TAKES.days} days. Look at it on the provider's own pages",
        sent + REFUND_TAKES,
    )


def _by_now(alert: SupportTicket, now: datetime) -> dict[str, Any] | None:
    """What the time that went by changes about an alert, if anything: what nobody has looked at gets more urgent, and what
    somebody took and then wrote nothing more about is open again."""
    if alert.status not in ("open", "in_progress"):
        return None
    words = [_when(n["at"]) for n in alert.notes if n["by"] != WATCH]
    left_alone = now - max([alert.created_at, *words]) >= again_after(alert.rule or "")
    levels: list[Priority] = ["high"] if left_alone else []
    since = alert.facts.get("since")
    if (left_alone or alert.status == "open") and since is not None and alert.rule in GROWS:
        levels.append(priority_after(now - datetime.fromisoformat(since)))
    level = min([alert.priority, *levels], key=RANK.__getitem__)  # never less urgent
    changes: dict[str, Any] = {"priority": level, "updated_at": now}
    if left_alone and alert.status == "in_progress":
        text = f"{alert.assigned_name or 'Somebody'} took it, and nobody has written anything since: it waits again"
        notes = [*alert.notes, {"at": now, "by": WATCH, "text": text}]
        return changes | {"status": "open", "assigned_to": None, "assigned_name": None, "notes": notes}
    return changes if level != alert.priority else None


def _still_here(open_alerts: Iterable[SupportTicket]) -> list[str]:
    return [a.order_id for a in open_alerts if a.order_id and a.id.startswith(NOT_GIVEN_BACK)]


def _alert_id(rule: str, order: Order) -> str:
    subject = (order.trip_id or order.id) if rule in TRIP_RULES else order.id
    return f"watch-{rule}-{subject}"


def _possible(trip: Sequence[Order]) -> set[str]:
    return {_alert_id(rule, order) for order in trip for rule in ORDER_RULES}


def _when(value: Any) -> datetime:
    at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _week(at: datetime) -> str:
    year, week, _ = at.astimezone(LAGOS).isocalendar()
    return f"{year}-W{week:02d}"
