"""Interstate waybill: destinations, quotes, booking, rider legs, hub operations and public tracking.

A waybill is an order with `vertical = waybill`, so payment, refunds and settlement follow the normal order pipeline
and every status change goes through `OrderService.transition`. Finer progress (picked up, at the hub, departed…)
lives in `order.waybill.stage` / `milestones`.

The first and last mile are separate internal rider jobs: parcel orders with `leg_of` = the waybill, no payment of
their own, dispatched like any same-city package. Hubs confirm custody in the Command Centre: they receive packages
(which also completes a first-mile rider job), record departures with the carrier's trip reference, record arrivals
(which starts door delivery or opens collection) and hand packages over against the recipient's collection code.
"""

from __future__ import annotations

import logging
import re
import secrets
import uuid
from collections.abc import Callable, Collection
from datetime import UTC, date, datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field

from ..domain.geo import haversine_km
from ..domain.logistics import (
    TRACKING_PATTERN,
    WAYBILL_STEPS,
    Hub,
    WaybillNetwork,
    delivery_window,
    stage_label,
    stage_step,
)
from ..domain.models import (
    DeliveryAddress,
    Fulfillment,
    Order,
    OrderEvent,
    ParcelDetails,
    ParcelStop,
    PaymentSummary,
    PriceBreakdown,
    SettlementTerms,
    Vertical,
    WaybillDetails,
    WaybillLegKind,
    WaybillMilestone,
    WaybillParty,
    WaybillQuote,
    WaybillQuoteRequest,
    WaybillStage,
)
from ..domain.notices import Notice
from ..domain.order_state import ActorType, OrderStatus
from ..domain.people import dialled
from ..domain.pricing import PricingConfig, PricingResult, compute_waybill_price, parcel_rider_pay
from ..domain.refunds import pay_for_coming
from ..domain.wording import bring_to_hub, package_at_hub, paid_all_the_same
from ..errors import (
    InvalidTransition,
    NotFound,
    OutOfDeliveryArea,
    PriceChanged,
    QuoteExpired,
    ValidationFailed,
)
from ..ledger.audit import AuditLog, what_changed
from ..repositories import Repositories, Transaction, to_doc
from ..security.rbac import Permission, Principal, require
from .infra import TaskQueue
from .notices import Notifier
from .orders import (
    ASK_RECIPIENT,
    PARCEL_MERCHANT_ID,
    TASK_UNPAID_EXPIRY,
    OrderService,
    new_code,
    unused_code,
)
from .parcels import reachable, refuse_cash_on_delivery

logger = logging.getLogger(__name__)
S = OrderStatus
A = ActorType
W = WaybillStage
WAYBILL_MERCHANT_ID = "gm-waybill"  # pseudo-merchant for waybill orders (no partner owns it)
QUOTE_TTL = timedelta(minutes=15)
_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
# YCW: Yummy Chops waybill. Codes made before 25 December 2026 (test servers only) start with GMW, from the old name.
EARLY_STAGES = {W.AWAITING_DROPOFF, W.PICKUP_SCHEDULED, W.PICKED_UP}
LEGS: tuple[WaybillLegKind, ...] = ("first_mile", "last_mile")
#: The team stopped it to look into it, or it was called off: nobody goes on with the package.
STOPPED = (S.DISPUTED, S.REFUND_PENDING, S.REFUNDED, S.PARTIALLY_REFUNDED, S.CANCELLED)
#: A rider job whose package is still where the rider should collect it, and one whose rider has it.
NOT_COLLECTED = (S.DRAFT, S.READY_FOR_PICKUP, S.RIDER_ASSIGNED)
WITH_THE_RIDER = (S.PICKED_UP, S.IN_TRANSIT)
#: The stages in which the next step is ours or a rider's, not the hub's or the sender's.
OURS_TO_MOVE = (None, W.PICKUP_SCHEDULED, W.AT_DESTINATION_HUB, W.OUT_FOR_DELIVERY)


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_tracking_code() -> str:
    return "YCW" + "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))


def eta_text(details: WaybillDetails) -> str:
    def fmt(d: date) -> str:
        return f"{d:%a} {d.day} {d:%b}"

    if details.eta_from == details.eta_to:
        return fmt(details.eta_from)
    return f"{fmt(details.eta_from)} – {fmt(details.eta_to)}"


class HubScanInput(BaseModel):
    hub_id: str = Field(max_length=40)
    tracking_code: str = Field(pattern=TRACKING_PATTERN)


class DepartInput(BaseModel):
    hub_id: str = Field(max_length=40)
    tracking_codes: list[str] = Field(min_length=1, max_length=200)
    trip_reference: str = Field(
        min_length=2, max_length=120
    )  # the carrier's trip, vehicle or manifest number


class CollectInput(HubScanInput):
    code: str = Field(pattern=r"^\d{4}$")  # the recipient's collection code


def _hub_stop(hub: Hub, city_name: str, instructions: str) -> ParcelStop:
    return ParcelStop(
        name=hub.name[:80],
        phone=hub.phone,
        line1=hub.address[:200],
        area=None,
        city=city_name,
        location=hub.location,
        instructions=instructions,
    )


def _address(stop: ParcelStop, label: str) -> DeliveryAddress:
    return DeliveryAddress(
        label=label[:40],
        line1=stop.line1,
        area=stop.area,
        city=stop.city,
        state=stop.city,
        location=stop.location,
        instructions=stop.instructions,
        contact_phone=stop.phone,
    )


def _hub_label(order: Order) -> str:
    """What the hub's staff read about a package."""
    w = order.waybill
    assert w is not None
    if order.status not in STOPPED or w.stage == W.DELIVERED:
        return stage_label(w)
    if order.status == S.DISPUTED:
        return "Stopped. Keep it here until our support team has decided"
    return "Cancelled. Keep it here for the sender"


def _refused(order: Order) -> InvalidTransition:
    w = order.waybill
    assert w is not None
    return InvalidTransition(f"Waybill {w.tracking_code}: {_hub_label(order)}")


def _party_stop(party: WaybillParty, city_name: str) -> ParcelStop:
    if party.location is None or not party.line1:
        raise ValidationFailed("An address is needed for a rider pickup or delivery")
    return ParcelStop(
        name=party.name,
        phone=party.phone,
        line1=party.line1,
        area=party.area,
        city=city_name,
        location=party.location,
        instructions=party.instructions,
    )


def _hub_view(hub: Hub) -> dict[str, Any]:
    return {
        "id": hub.id,
        "name": hub.name,
        "city": hub.city,
        "kind": hub.kind,
        "address": hub.address,
        "location": hub.location.model_dump(),
        "phone": hub.phone,
        "hours": hub.hours,
        "accepts_dropoff": hub.accepts_dropoff,
        "offers_collection": hub.offers_collection,
        "is_sample": hub.is_sample,
    }


def waybill_quote_view(quote: WaybillQuote) -> dict[str, Any]:
    data = quote.model_dump(mode="json")
    data.pop("settlement", None)  # carrier and rider costs are internal
    data["eta_text"] = eta_text(quote.details)
    return data


class WaybillService:
    def __init__(
        self,
        repos: Repositories,
        orders: OrderService,
        *,
        tasks: TaskQueue,
        notifier: Notifier,
        audit: AuditLog,
        unpaid_order_ttl_seconds: int = 1800,
        sample_network_bookable: bool = True,
    ) -> None:
        self.repos = repos
        self.orders = orders
        self.tasks = tasks
        self.notifier = notifier
        self.audit = audit
        self.unpaid_ttl = unpaid_order_ttl_seconds
        #: Sample hubs and carriers (the network before a real one is saved) can be booked in local and test only.
        self.sample_network_bookable = sample_network_bookable

    async def network(self) -> WaybillNetwork:
        return await self.repos.get_waybill_network()

    async def open_network(self) -> WaybillNetwork:
        """What customers see, price and book: everything in local and test, only the real routes anywhere else. A
        sample hub left in the list would be picked for a customer near it, and their real route refused."""
        net = await self.network()
        return net if self.sample_network_bookable else net.real_routes()

    async def bookable(self) -> bool:
        """Whether customers can book interstate waybills at all: where sample routes may be booked (local and test),
        or once a route runs through real hubs and a real carrier. The website and the apps say "coming soon" otherwise.
        """
        return self.sample_network_bookable or (await self.network()).has_real_route()

    # ============================================================================ catalogue
    async def origins(self) -> list[dict[str, Any]]:
        net = await self.open_network()
        out = []
        for city_id in net.origins():
            city = net.city(city_id)
            if city is None:
                continue
            out.append(
                {
                    "id": city.id,
                    "name": city.name,
                    "state": city.state,
                    "home_pickup": city.door_service,
                    "dropoff_hubs": [_hub_view(h) for h in net.hubs_in(city.id, dropoff=True)],
                }
            )
        return out

    async def destinations(self, origin_city: str) -> dict[str, Any]:
        net = await self.open_network()
        cfg = await self.repos.get_pricing_config()
        origin = net.city(origin_city)
        lanes = net.destinations(origin_city)
        # With no route open at all, the answer is an empty list that says so (bookable: false, "coming soon"), not
        # "not found": only a city without a route while others are open is one we don't send from yet.
        if origin is None or (net.lanes and not lanes):
            raise NotFound("We don't send waybills from that city yet")
        destinations = []
        for lane in lanes:
            dest = net.city(lane.destination_city)
            carrier = net.carrier(lane.carrier_id)
            if dest is None or carrier is None:
                continue
            cheapest = compute_waybill_price(
                lane=lane,
                size=min(lane.base_by_size_kobo, key=lambda size: lane.base_by_size_kobo[size]),
                weight_kg=0.5,
                max_weight_kg=max(net.max_kg_by_size.values()),
                service_fee_kobo=net.service_fee_kobo,
                pickup_km=None,
                delivery_km=None,
                cfg=cfg,
            )
            destinations.append(
                {
                    "city": dest.id,
                    "name": dest.name,
                    "state": dest.state,
                    "door_delivery": dest.door_service,
                    "transit_days": [lane.transit_days_min, lane.transit_days_max],
                    "from_kobo": cheapest.breakdown.total_kobo,  # small package, drop-off and collection
                    "carrier": carrier.name,
                    "collection_hubs": [_hub_view(h) for h in net.hubs_in(dest.id, collection=True)],
                }
            )
        return {
            "origin": {"id": origin.id, "name": origin.name, "home_pickup": origin.door_service},
            "dropoff_hubs": [_hub_view(h) for h in net.hubs_in(origin.id, dropoff=True)],
            "destinations": destinations,
            "max_kg_by_size": {k.value: v for k, v in net.max_kg_by_size.items()},
            "bookable": await self.bookable(),  # false: the routes are shown as coming soon (Yummy says so too)
        }

    # ============================================================================ quotes
    async def price(
        self, req: WaybillQuoteRequest, *, now: datetime | None = None
    ) -> tuple[PricingResult, WaybillDetails, float | None, float | None, WaybillNetwork]:
        """Validate a shipment against the live network and price it. All amounts come from `pricing.py`."""
        now = now or utcnow()
        reachable("sender", req.sender.phone)
        reachable("recipient", req.recipient.phone)
        net = await self.open_network()
        cfg = await self.repos.get_pricing_config()
        if req.origin_city == req.destination_city:
            raise ValidationFailed(
                "Both addresses are in the same city: book a same-city package delivery instead"
            )
        origin, dest = net.city(req.origin_city), net.city(req.destination_city)
        lane = net.lane(req.origin_city, req.destination_city)
        if not net.lanes:  # nothing but sample routes: never take money for a placeholder hub or carrier
            raise OutOfDeliveryArea("Interstate waybills are not open for booking yet")
        if origin is None or dest is None or lane is None:
            raise OutOfDeliveryArea(
                "We don't run waybills on that route yet",
                details={"origins": net.origins()},
            )
        carrier = net.carrier(lane.carrier_id)
        if carrier is None:
            raise OutOfDeliveryArea("This route is not available right now")

        pickup_km = delivery_km = None
        if req.first_mile == "pickup":
            if not origin.door_service:
                raise ValidationFailed(
                    f"Home pickup isn't available in {origin.name}; drop the package at a hub"
                )
            self._check_address(req.sender, cfg, origin.id, origin.name, "pickup")
        origin_hub = (
            net.hub(req.origin_hub_id)
            if req.origin_hub_id
            else net.nearest_hub(origin.id, req.sender.location, dropoff=True)
        )
        if origin_hub is None or origin_hub.city != origin.id or not origin_hub.accepts_dropoff:
            raise ValidationFailed("Choose a hub in the sending city")
        if req.first_mile == "pickup":
            assert req.sender.location is not None
            pickup_km = haversine_km(req.sender.location, origin_hub.location)

        if req.last_mile == "door":
            if not dest.door_service:
                raise ValidationFailed(
                    f"Door delivery isn't available in {dest.name} yet; the recipient can collect at the hub"
                )
            self._check_address(req.recipient, cfg, dest.id, dest.name, "delivery")
        dest_hub = (
            net.hub(req.destination_hub_id)
            if req.destination_hub_id
            else net.nearest_hub(
                dest.id,
                req.recipient.location if req.last_mile == "door" else None,
                collection=req.last_mile == "collect",
            )
        )
        if (
            dest_hub is None
            or dest_hub.city != dest.id
            or (req.last_mile == "collect" and not dest_hub.offers_collection)
        ):
            raise ValidationFailed("Choose a collection point in the destination city")
        if req.last_mile == "door":
            assert req.recipient.location is not None
            delivery_km = haversine_km(dest_hub.location, req.recipient.location)

        result = compute_waybill_price(
            lane=lane,
            size=req.size,
            weight_kg=req.weight_kg,
            max_weight_kg=net.max_kg_by_size[req.size],
            service_fee_kobo=net.service_fee_kobo,
            pickup_km=pickup_km,
            delivery_km=delivery_km,
            cfg=cfg,
        )
        eta_from, eta_to = delivery_window(lane, now, first_mile=req.first_mile, last_mile=req.last_mile)
        details = WaybillDetails(
            lane_id=lane.id,
            carrier_id=carrier.id,
            carrier_name=carrier.name,
            origin_city=origin.id,
            destination_city=dest.id,
            origin_city_name=origin.name,
            destination_city_name=dest.name,
            origin_hub_id=origin_hub.id,
            destination_hub_id=dest_hub.id,
            origin_hub_name=origin_hub.name,
            origin_hub_address=origin_hub.address,
            origin_hub_hours=origin_hub.hours,
            destination_hub_name=dest_hub.name,
            destination_hub_address=dest_hub.address,
            destination_hub_hours=dest_hub.hours,
            first_mile=req.first_mile,
            last_mile=req.last_mile,
            sender=req.sender,
            recipient=req.recipient,
            size=req.size,
            weight_kg=req.weight_kg,
            category=req.category,
            description=req.description.strip(),
            declared_value_kobo=req.declared_value_kobo,
            eta_from=eta_from,
            eta_to=eta_to,
        )
        return result, details, pickup_km, delivery_km, net

    @staticmethod
    def _check_address(
        party: WaybillParty, cfg: PricingConfig, city_id: str, city_name: str, what: str
    ) -> None:
        if party.location is None or not party.line1:
            raise ValidationFailed(f"Enter the {what} address")
        zone = cfg.zone_for(party.location)
        if zone is None or zone.city != city_id:
            raise OutOfDeliveryArea(f"The {what} address is outside our {city_name} delivery area")

    async def create_quote(self, principal: Principal, req: WaybillQuoteRequest) -> WaybillQuote:
        refuse_cash_on_delivery(req.cod_amount_kobo)
        now = utcnow()
        result, details, pickup_km, delivery_km, net = await self.price(req, now=now)
        quote = WaybillQuote(
            id=uuid.uuid4().hex,
            customer_id=principal.uid,
            details=details,
            breakdown=result.breakdown,
            settlement=result.settlement,
            pickup_km=round(pickup_km, 3) if pickup_km is not None else None,
            delivery_km=round(delivery_km, 3) if delivery_km is not None else None,
            network_version=net.version,
            created_at=now,
            expires_at=now + QUOTE_TTL,
        )
        await self.repos.waybill_quotes.create(quote)
        return quote

    async def get_quote(self, principal: Principal, quote_id: str) -> WaybillQuote:
        quote = await self.repos.waybill_quotes.get(quote_id)
        if quote is None or quote.customer_id != principal.uid:
            raise NotFound("Quote not found")
        return quote

    # ============================================================================ booking
    async def create_order(self, principal: Principal, quote_id: str, *, channel: str = "app") -> Order:
        """Create the waybill order from a quote (idempotent per quote), re-priced against live configuration."""
        quote = await self.get_quote(principal, quote_id)
        if quote.order_id:
            return await self.orders.get(quote.order_id)
        await self.orders.blocks.ensure_may_order(
            principal.uid, phones=[principal.phone, quote.details.sender.phone], emails=[principal.email]
        )
        now = utcnow()
        if quote.expires_at < now:
            raise QuoteExpired("Your price quote expired; please get a new price")
        d = quote.details
        result, fresh, *_ = await self.price(
            WaybillQuoteRequest(
                origin_city=d.origin_city,
                destination_city=d.destination_city,
                first_mile=d.first_mile,
                last_mile=d.last_mile,
                origin_hub_id=d.origin_hub_id,
                destination_hub_id=d.destination_hub_id,
                sender=d.sender,
                recipient=d.recipient,
                size=d.size,
                weight_kg=d.weight_kg,
                category=d.category,
                description=d.description,
                declared_value_kobo=d.declared_value_kobo,
            ),
            now=now,
        )
        if result.breakdown.total_kobo != quote.breakdown.total_kobo:
            raise PriceChanged(
                "Waybill prices changed since your quote; please review the new price",
                details={
                    "quoted_total_kobo": quote.breakdown.total_kobo,
                    "new_total_kobo": result.breakdown.total_kobo,
                },
            )
        net = await self.network()
        origin_hub = net.hub(fresh.origin_hub_id)
        assert origin_hub is not None
        door = fresh.last_mile == "door"
        for _ in range(3):
            code = new_tracking_code()
            order_id = uuid.uuid4().hex
            details = fresh.model_copy(update={"tracking_code": code})
            recipient = details.recipient
            order = Order(
                id=order_id,
                short_code=await unused_code(self.repos.orders, "short_code"),
                vertical=Vertical.WAYBILL,
                customer_id=principal.uid,
                customer_name=principal.name,
                customer_phone=dialled(principal.phone or details.sender.phone),
                restaurant_id=WAYBILL_MERCHANT_ID,
                restaurant_name=f"Waybill to {details.destination_city_name}",
                restaurant_location=origin_hub.location,
                restaurant_address=origin_hub.address,
                status=S.DRAFT,
                fulfillment=Fulfillment.DELIVERY if door else Fulfillment.PICKUP,
                lines=[],
                breakdown=quote.breakdown,
                settlement=quote.settlement,
                delivery_address=DeliveryAddress(
                    label=f"Recipient: {recipient.name}"[:40],
                    line1=recipient.line1 or "",
                    area=recipient.area,
                    city=details.destination_city_name,
                    state=details.destination_city_name,
                    location=recipient.location,
                    instructions=recipient.instructions,
                    contact_phone=recipient.phone,
                )
                if door and recipient.location is not None and recipient.line1
                else None,
                quote_id=quote.id,
                channel=channel,  # type: ignore[arg-type]
                waybill=details,
                created_at=now,
                updated_at=now,
            )
            event = OrderEvent(
                id=uuid.uuid4().hex,
                order_id=order_id,
                from_status=None,
                to_status=S.DRAFT,
                actor_type=A.CUSTOMER,
                actor_id=principal.uid,
                at=now,
                metadata={"channel": channel, "vertical": "waybill", "tracking_code": code},
            )

            async def fn(
                tx: Transaction, order: Order = order, event: OrderEvent = event, code: str = code
            ) -> str | None:
                qdata = await tx.get(f"waybill_quotes/{quote.id}")
                if qdata and qdata.get("order_id"):
                    return str(qdata["order_id"])
                if await tx.get(self.repos.waybill_code_path(code)) is not None:
                    return None  # tracking number already used: try another
                tx.update(f"waybill_quotes/{quote.id}", {"order_id": order.id})
                tx.create(f"orders/{order.id}", to_doc(order))
                tx.create(f"order_events/{event.id}", to_doc(event))
                tx.create(self.repos.waybill_code_path(code), {"order_id": order.id, "created_at": now})
                return order.id

            created_id = await self.repos.store.run_transaction(fn)
            if created_id is None:
                continue
            if created_id != order_id:
                return await self.orders.get(created_id)
            await self.tasks.enqueue(
                TASK_UNPAID_EXPIRY, {"order_id": order_id}, delay_seconds=self.unpaid_ttl
            )
            return order
        raise InvalidTransition("Could not allocate a tracking number; please try again")

    # ============================================================================ lifecycle (events)
    async def on_paid(self, payload: dict[str, Any]) -> None:
        """`waybill.paid`: book the rider pickup, or ask the sender to drop the package at the hub."""
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order is not None and order.waybill is not None:
            await self._go_on(order)

    async def on_leg_event(self, payload: dict[str, Any]) -> None:
        """A rider took one of its jobs, gave it back, collected the package or brought it: the waybill moves on."""
        leg = await self.repos.orders.get(str(payload["order_id"]))
        parent = await self.repos.orders.get(leg.leg_of) if leg is not None and leg.leg_of else None
        if parent is not None and parent.waybill is not None:
            await self._go_on(parent)

    async def repair(self, older_than: timedelta = timedelta(minutes=2)) -> dict[str, int]:
        """The sweep: waybills whose next step was lost on the way. Safe to repeat."""
        cutoff, moved = utcnow() - older_than, 0
        for order in await self.repos.orders.find(
            where=[
                ("vertical", "==", Vertical.WAYBILL.value),
                ("status", "in", [S.PAID.value, S.IN_TRANSIT.value]),
            ],
            limit=2000,
        ):
            w = order.waybill
            if w is None or w.stage not in OURS_TO_MOVE or order.updated_at > cutoff:
                continue
            try:
                moved += await self._go_on(order)
            except Exception:  # one odd waybill must not keep the others waiting
                logger.exception("waybill not moved on", extra={"extra_fields": {"order_id": order.id}})
        # Riders who are still on the way for a waybill that was stopped.
        legs = await self.repos.orders.find(
            where=[
                ("leg_kind", "in", list(LEGS)),
                ("status", "in", [s.value for s in (*NOT_COLLECTED, *WITH_THE_RIDER)]),
            ],
            limit=2000,
        )
        parents = {leg.leg_of for leg in legs if leg.leg_of and leg.recalled_at is None}
        for order in (await self.repos.orders.get_many(sorted(parents))).values():
            if order.updated_at > cutoff:
                continue
            try:
                moved += await self._stop_riders(order)
            except Exception:
                logger.exception("riders not stopped", extra={"extra_fields": {"order_id": order.id}})
        return {"waybills_moved_on": moved}

    async def _go_on(self, order: Order) -> bool:
        """Brings a waybill up to date with its payment and its rider jobs, step by step. It only does what is missing, so
        it can be told twice, late, or by the sweep. True when something was missing."""
        moved = False
        for _ in range(len(W)):
            try:
                if not await self._next_step(order):
                    break
                moved = True
            except InvalidTransition:  # somebody else was a moment faster: look again
                logger.info("waybill moved on", extra={"extra_fields": {"order_id": order.id}})
            order = await self.orders.get(order.id)
        return moved

    async def _next_step(self, order: Order) -> bool:
        """The news goes out before its step is saved: when the server stops in between, this runs again, and nobody is told
        twice."""
        w = order.waybill
        assert w is not None
        if order.status == S.PAID and w.stage in (None, W.PICKUP_SCHEDULED):
            return await self._from_the_sender(order, w)
        if w.stage == W.AT_DESTINATION_HUB and w.last_mile == "collect" and order.status == S.IN_TRANSIT:
            return await self._ready_to_collect(order, w)
        if w.stage in (W.AT_DESTINATION_HUB, W.OUT_FOR_DELIVERY) and w.last_mile == "door":
            return await self._to_the_door(order, w)
        return False

    async def _from_the_sender(self, order: Order, w: WaybillDetails) -> bool:
        await self.orders.issue_codes(order)
        if w.first_mile != "pickup":
            if w.stage is not None:
                return False
            hub = (await self.network()).hub(w.origin_hub_id)
            where = f"{hub.name}, {hub.address} ({hub.hours})" if hub else w.origin_hub_name
            await self._notify(
                order,
                "Drop off your package",
                f"We have your payment. Take the package to {where} and give tracking number {w.tracking_code}. Write "
                "the number on it.",
                once=W.AWAITING_DROPOFF,
            )
            return bool(
                await self._milestone(
                    order.id, W.AWAITING_DROPOFF, hub_id=w.origin_hub_id, allowed={None}, only={S.PAID}
                )
            )
        if w.stage is None:
            return bool(
                await self._milestone(
                    order.id, W.PICKUP_SCHEDULED, hub_id=w.origin_hub_id, allowed={None}, only={S.PAID}
                )
            )
        leg = await self.repos.orders.get(_leg_id(order, "first_mile"))
        if leg is None or leg.status == S.DRAFT:
            await self._notify(
                order,
                "Pickup booked",
                f"We have your payment. A rider will collect your package and take it to {w.origin_hub_name}. "
                f"Tracking number {w.tracking_code}.",
                once=W.PICKUP_SCHEDULED,
            )
            await self._start_leg(order, "first_mile")
            return True
        if leg.picked_up_at is not None and leg.status != S.CANCELLED:
            await self._notify(
                order,
                "Package collected",
                f"{leg.rider_name or 'Your rider'} is taking your package to {w.origin_hub_name}.",
                once=W.PICKED_UP,
            )
            return bool(
                await self._milestone(order.id, W.PICKED_UP, hub_id=None, allowed={W.PICKUP_SCHEDULED})
            )
        taken = leg.status == S.RIDER_ASSIGNED
        if taken == w.pickup_taken:
            return False
        return bool(
            await self._change(
                order.id, lambda now: {"pickup_taken": taken} if now.stage == W.PICKUP_SCHEDULED else None
            )
        )

    async def _ready_to_collect(self, order: Order, w: WaybillDetails) -> bool:
        hub = (await self.network()).hub(w.destination_hub_id)
        where = f"{hub.name} ({hub.hours})" if hub else w.destination_hub_name
        await self._notify(
            order,
            "Ready for collection",
            f"{w.recipient.name} can collect the package at {where} with the collection code from your app.",
            once=W.READY_FOR_COLLECTION,
        )
        return bool(
            await self._milestone(
                order.id,
                W.READY_FOR_COLLECTION,
                hub_id=w.destination_hub_id,
                allowed={W.AT_DESTINATION_HUB},
                only={S.IN_TRANSIT},
            )
        )

    async def _to_the_door(self, order: Order, w: WaybillDetails) -> bool:
        leg = await self.repos.orders.get(_leg_id(order, "last_mile"))
        if leg is None or leg.status == S.DRAFT:
            if order.status != S.IN_TRANSIT:
                return False  # stopped, to be looked into: nobody is sent on the way
            await self._notify(
                order,
                f"Arrived in {w.destination_city_name}",
                f"A rider will deliver your package to {w.recipient.name}. They need the delivery code from your app.",
                once=W.AT_DESTINATION_HUB,
            )
            await self._start_leg(order, "last_mile")
            return True
        if leg.back_at_hub:
            return False  # it was stopped on the way: the job is done, the delivery is not
        rider = leg.rider_name or "Your rider"
        if leg.delivered_at is not None:
            note = f"Delivered by {rider}"
            if (
                order.status != S.IN_TRANSIT
            ):  # the team stopped it meanwhile: it says so, and the team decides
                return bool(
                    await self._milestone(
                        order.id,
                        W.DELIVERED,
                        hub_id=w.destination_hub_id,
                        note=note,
                        allowed={w.stage},
                        delivered_at=leg.delivered_at,
                    )
                )
            await self._deliver(
                order,
                actor=A.SYSTEM,
                actor_id="waybills",
                reason=None,
                note=note,
                allowed={W.AT_DESTINATION_HUB, W.OUT_FOR_DELIVERY},
            )
            return True
        if leg.picked_up_at is None or leg.status == S.CANCELLED or w.stage != W.AT_DESTINATION_HUB:
            return False
        if order.status == S.IN_TRANSIT:  # else the team has stopped it, and the rider brings it back
            await self._notify(
                order,
                "Out for delivery",
                f"{rider} is delivering your package to {w.recipient.name}.",
                once=W.OUT_FOR_DELIVERY,
            )
        return bool(
            await self._milestone(
                order.id, W.OUT_FOR_DELIVERY, hub_id=w.destination_hub_id, allowed={W.AT_DESTINATION_HUB}
            )
        )

    async def on_stopped(self, payload: dict[str, Any]) -> None:
        """The team stopped a waybill to look into it. It stays at the stage it has reached: they may decide either way."""
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order is not None and order.waybill is not None:
            await self._stop_riders(order)

    async def on_called_off(self, payload: dict[str, Any]) -> None:
        """A waybill was refunded or cancelled, or one of its rider jobs was."""
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order is not None and order.is_leg:
            await self._pay_for_coming(order)
        if order is None or order.waybill is None:
            return
        await self._stop_riders(order)
        if order.waybill.stage not in (W.DELIVERED, W.CANCELLED):
            open_stages: set[WaybillStage | None] = {None, *(set(W) - {W.DELIVERED, W.CANCELLED})}
            await self._milestone(order.id, W.CANCELLED, hub_id=None, allowed=open_stages)

    async def _pay_for_coming(self, leg: Order) -> None:
        """The rider stood at the door already when the job was called off: they are paid like the rider of any package."""
        kobo = pay_for_coming(leg, (await self.repos.get_pricing_config()).refunds)
        if leg.rider_id is None or not kobo:
            return
        await self.orders.payments.settle_leg(leg, kobo)
        await self.notifier.notify_user(
            leg.rider_id,
            *paid_all_the_same(leg, kobo, "rider"),
            kind=Notice.RIDER_PAYOUT,
            once=f"{leg.id}:paid",
        )

    async def on_completed(self, payload: dict[str, Any]) -> None:
        """Our team completed a waybill that it had stopped: the recipient has the package, so whoever was bringing it is
        done, and the tracking page says so."""
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order is None or order.waybill is None or order.waybill.stage in (W.DELIVERED, W.CANCELLED):
            return
        leg = await self.repos.orders.get(_leg_id(order, "last_mile"))
        if leg is not None and leg.status in WITH_THE_RIDER:
            await self.orders.transition(
                leg.id,
                S.DELIVERED,
                actor_type=A.STAFF,
                actor_id=str(payload.get("actor_id") or "waybills"),
                reason="Our team confirmed that the package arrived",
                patch={"delivered_at": utcnow()},
            )
        open_stages: set[WaybillStage | None] = {None, *(set(W) - {W.DELIVERED, W.CANCELLED})}
        await self._milestone(
            order.id, W.DELIVERED, hub_id=None, note="Confirmed by our team", allowed=open_stages
        )

    async def _stop_riders(self, order: Order) -> bool:
        """Nobody goes on with the package of a waybill that was stopped or called off: a rider who does not have it yet
        need not go, and one who has it brings it to the hub. Safe to repeat; true when there was something to stop."""
        if order.status not in STOPPED:
            return False
        stopped = False
        for kind in LEGS:
            for _ in range(3):  # looked at again when the rider collects it, or brings it, at this moment
                leg = await self.repos.orders.get(_leg_id(order, kind))
                if leg is None:
                    break
                try:
                    if leg.status in NOT_COLLECTED:
                        await self.orders.transition(
                            leg.id,
                            S.CANCELLED,
                            actor_type=A.SYSTEM,
                            actor_id="waybills",
                            reason="The waybill was stopped or called off",
                            patch={
                                "cancelled_at": utcnow(),
                                "cancelled_by": "system",
                                "cancellation_reason": "waybill_called_off",
                            },
                        )
                        stopped = True
                    elif leg.status in WITH_THE_RIDER:
                        stopped |= await self._call_back(order, leg)
                    break
                except InvalidTransition:
                    logger.info("rider job moved on", extra={"extra_fields": {"order_id": leg.id}})
        return stopped

    async def _call_back(self, order: Order, leg: Order) -> bool:
        """The rider has the package: they bring it to the hub, where one from the sender was going anyway."""
        w = order.waybill
        assert w is not None and leg.parcel is not None
        back = leg.leg_kind == "last_mile"
        hub = (await self.network()).hub(w.destination_hub_id if back else w.origin_hub_id)
        if hub is None:
            raise NotFound("Hub not found")
        now = utcnow()
        changes: dict[str, Any] = {"recalled_at": now}
        if back:
            stop = _hub_stop(
                hub, w.destination_city_name, f"Waybill {w.tracking_code}: give it back to the hub staff"
            )
            address, parcel = _address(stop, "Hub"), leg.parcel.model_copy(update={"dropoff": stop})
            turned = leg.model_copy(update={"delivery_address": address, "parcel": parcel})
            at = await self.orders.arrivals.expected([turned], now)
            changes |= {
                "delivery_address": to_doc(address),
                "parcel": to_doc(parcel),
                "arrived_at_door_at": None,  # they were at the recipient's, not at the hub
                "estimated_delivery_at": at,
                "promised_delivery_at": at,
            }
        _, news = await self.orders.record(
            leg.id,
            lambda o: changes if o.status in WITH_THE_RIDER and o.recalled_at is None else None,
            note="called_back",
            actor_type=A.SYSTEM,
            actor_id="waybills",
        )
        if leg.rider_id:
            await self.notifier.notify_user(
                leg.rider_id,
                *bring_to_hub(w, hub, back=back),
                {"order_id": leg.id},
                kind=Notice.JOB,
                once=f"{leg.id}:called-back",
            )
        return news

    # ============================================================================ hub operations
    async def hub_board(self, principal: Principal, hub_id: str) -> dict[str, Any]:
        require(principal, Permission.HUB_OPERATE)
        net = await self.network()
        hub = net.hub(hub_id)
        if hub is None:
            raise NotFound("Hub not found")
        orders = await self.repos.orders.find(
            where=[
                ("vertical", "==", Vertical.WAYBILL.value),
                ("status", "in", [S.PAID.value, S.IN_TRANSIT.value]),
            ],
            limit=2000,
        )

        def pick(origin: bool, stages: set[WaybillStage]) -> list[dict[str, Any]]:
            rows = [
                o
                for o in orders
                if o.waybill is not None
                and o.waybill.stage in stages
                and (o.waybill.origin_hub_id if origin else o.waybill.destination_hub_id) == hub.id
            ]
            return [self._hub_item(o) for o in sorted(rows, key=lambda o: o.updated_at)]

        return {
            "hub": _hub_view(hub),
            "expected": pick(True, EARLY_STAGES),
            "at_hub": pick(True, {W.AT_ORIGIN_HUB}),
            "incoming": pick(False, {W.DEPARTED}),
            "out_for_delivery": pick(False, {W.AT_DESTINATION_HUB, W.OUT_FOR_DELIVERY}),
            "for_collection": pick(False, {W.READY_FOR_COLLECTION}),
        }

    async def hubs(self, principal: Principal) -> list[dict[str, Any]]:
        require(principal, Permission.HUB_OPERATE)
        net = await self.network()
        return [{**_hub_view(h), "city_name": net.city_name(h.city)} for h in net.hubs]

    async def _brought_back(self, principal: Principal, hub: Hub, order: Order) -> Order | None:
        """A rider brings the package of a waybill that was stopped or called off: it stays at the hub, and their job is
        done. None when no rider has it."""
        w = order.waybill
        assert w is not None
        if order.status not in STOPPED:
            return None
        for kind in LEGS:
            leg = await self.repos.orders.get(_leg_id(order, kind))
            # `back_at_hub`: scanned again, because the first time may have ended after the rider's part.
            if leg is None or not (leg.status in WITH_THE_RIDER or leg.back_at_hub):
                continue
            first = kind == "first_mile"
            if hub.id != (w.origin_hub_id if first else w.destination_hub_id):
                name = w.origin_hub_name if first else w.destination_hub_name
                raise ValidationFailed(f"This package goes to {name}")
            now = utcnow()
            if not leg.back_at_hub:
                await self.orders.transition(
                    leg.id,
                    S.DELIVERED,
                    actor_type=A.STAFF,
                    actor_id=principal.uid,
                    reason=f"Received at {hub.name}",
                    patch={"delivered_at": now, "back_at_hub": True, "recalled_at": leg.recalled_at or now},
                )
            await self._milestone(
                order.id,
                W.AT_DESTINATION_HUB,
                hub_id=hub.id,
                note=f"Brought back by {leg.rider_name or 'the rider'}",
                allowed={W.OUT_FOR_DELIVERY},
            )
            order = await self.orders.get(order.id)
            await self.notifier.notify_user(
                order.customer_id,
                *package_at_hub(order, w, hub),
                {"order_id": order.id},
                kind=Notice.ORDER,
                once=f"{order.id}:waybill:back:{kind}",
            )
            return order
        return None

    async def receive(self, principal: Principal, data: HubScanInput) -> dict[str, Any]:
        """The origin hub takes the package in: completes a first-mile rider job; the waybill goes in transit."""
        require(principal, Permission.HUB_OPERATE)
        hub, parent = await self._hub_and_waybill(data.hub_id, data.tracking_code)
        if (stopped := await self._brought_back(principal, hub, parent)) is not None:
            return self._hub_item(stopped)
        w = parent.waybill
        assert w is not None
        if w.origin_hub_id != hub.id:
            raise ValidationFailed(f"This package is booked into {w.origin_hub_name}")
        if parent.status == S.IN_TRANSIT and w.stage == W.AT_ORIGIN_HUB:
            await self._received(parent, hub)  # scanned again: the first time may have ended before this
        if parent.status != S.PAID or w.stage not in EARLY_STAGES:
            raise _refused(parent)
        now = utcnow()
        leg = await self.repos.orders.get(w.first_mile_order_id) if w.first_mile_order_id else None
        if leg is not None and leg.status in (S.PICKED_UP, S.IN_TRANSIT):
            await self.orders.transition(
                leg.id,
                S.DELIVERED,
                actor_type=A.STAFF,
                actor_id=principal.uid,
                reason=f"Received at {hub.name}",
                patch={"delivered_at": now},
            )
        elif leg is not None and leg.status in (S.DRAFT, S.READY_FOR_PICKUP, S.RIDER_ASSIGNED):
            await self.orders.transition(
                leg.id,
                S.CANCELLED,
                actor_type=A.STAFF,
                actor_id=principal.uid,
                reason="Sender brought the package to the hub",
                patch={
                    "cancelled_at": now,
                    "cancelled_by": "staff",
                    "cancellation_reason": "dropped_at_hub",
                },
            )
        updated = await self.orders.transition(
            parent.id,
            S.IN_TRANSIT,
            actor_type=A.STAFF,
            actor_id=principal.uid,
            reason=f"Received at {hub.name}",
            patch=self._milestone_patch(W.AT_ORIGIN_HUB, hub.id),
            check=self._expect(S.PAID, EARLY_STAGES),
        )
        await self._received(updated, hub)
        return self._hub_item(updated)

    async def _received(self, order: Order, hub: Hub) -> None:
        w = order.waybill
        assert w is not None
        await self._notify(
            order,
            "At the hub",
            f"Your package is at {hub.name} and leaves on the next departure to {w.destination_city_name}.",
            once=W.AT_ORIGIN_HUB,
        )

    async def _left(self, order: Order, hub: Hub) -> None:
        w = order.waybill
        assert w is not None
        await self._notify(
            order,
            "On the way",
            f"Your package left {hub.name} for {w.destination_city_name}. Expected {eta_text(w)}.",
            once=W.DEPARTED,
        )

    async def depart(self, principal: Principal, data: DepartInput) -> dict[str, Any]:
        """Packages leave the origin hub with a carrier (one trip reference for the whole load)."""
        require(principal, Permission.HUB_OPERATE)
        net = await self.network()
        hub = net.hub(data.hub_id)
        if hub is None:
            raise NotFound("Hub not found")
        departed: list[str] = []
        skipped: list[dict[str, str]] = []
        for code in dict.fromkeys(c.strip().upper() for c in data.tracking_codes):
            try:
                parent = await self._by_code(code)
            except NotFound:
                skipped.append({"tracking_code": code, "reason": "Not found"})
                continue
            w = parent.waybill
            assert w is not None
            if w.origin_hub_id != hub.id or w.stage != W.AT_ORIGIN_HUB or parent.status != S.IN_TRANSIT:
                if (w.origin_hub_id, w.stage, parent.status) == (hub.id, W.DEPARTED, S.IN_TRANSIT):
                    await self._left(parent, hub)  # scanned again: the first time may have ended before this
                skipped.append({"tracking_code": code, "reason": _hub_label(parent)})
                continue
            updated = await self._milestone(
                parent.id,
                W.DEPARTED,
                hub_id=hub.id,
                note=f"Trip {data.trip_reference}",
                allowed={W.AT_ORIGIN_HUB},
                only={S.IN_TRANSIT},
                extra={"trip_reference": data.trip_reference},
            )
            if updated is None:  # somebody scanned it, or our team stopped it, at the same moment
                skipped.append(
                    {"tracking_code": code, "reason": _hub_label(await self.orders.get(parent.id))}
                )
                continue
            departed.append(code)
            await self._left(updated, hub)
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="waybills.departed",
            resource_type="hub",
            resource_id=hub.id,
            details={"trip_reference": data.trip_reference, "departed": departed, "skipped": skipped},
        )
        return {"departed": departed, "skipped": skipped}

    async def arrive(self, principal: Principal, data: HubScanInput) -> dict[str, Any]:
        """The destination hub takes the package in: door delivery is dispatched, or collection opens."""
        require(principal, Permission.HUB_OPERATE)
        hub, parent = await self._hub_and_waybill(data.hub_id, data.tracking_code)
        if (stopped := await self._brought_back(principal, hub, parent)) is not None:
            return self._hub_item(stopped)
        w = parent.waybill
        assert w is not None
        if w.destination_hub_id != hub.id:
            raise ValidationFailed(f"This package is going to {w.destination_hub_name}")
        updated = await self._milestone(parent.id, W.AT_DESTINATION_HUB, hub_id=hub.id, allowed={W.DEPARTED})
        # Scanned again because the first time stopped halfway: it goes on from there.
        again = updated is None and w.stage == W.AT_DESTINATION_HUB
        if updated is None and not (again and await self._go_on(parent)):
            raise _refused(parent)
        if updated is not None:
            await self._go_on(updated)
        return self._hub_item(await self.orders.get(parent.id))

    async def collect(self, principal: Principal, data: CollectInput) -> dict[str, Any]:
        """The recipient collects at the destination hub with the collection code."""
        require(principal, Permission.HUB_OPERATE)
        hub, parent = await self._hub_and_waybill(data.hub_id, data.tracking_code)
        w = parent.waybill
        assert w is not None
        if w.destination_hub_id != hub.id:
            raise ValidationFailed(f"This package is collected at {w.destination_hub_name}")
        if parent.status != S.IN_TRANSIT or w.stage != W.READY_FOR_COLLECTION:
            raise _refused(parent)
        await self.orders.verify_code(
            parent.id, "pickup_code", data.code, ask=ASK_RECIPIENT, called="collection"
        )
        updated = await self._deliver(
            parent,
            actor=A.STAFF,
            actor_id=principal.uid,
            reason=f"Collected at {hub.name}",
            note=f"Collected at {hub.name}",
            allowed={W.READY_FOR_COLLECTION},
        )
        return self._hub_item(updated)

    # ============================================================================ public tracking
    async def track(self, tracking_code: str) -> dict[str, Any]:
        """Public tracking by number: progress only (no names, phones or addresses)."""
        order = await self._by_code(tracking_code.strip().upper())
        w = order.waybill
        assert w is not None
        net = await self.network()

        def place(hub_id: str | None) -> str | None:
            hub = net.hub(hub_id) if hub_id else None
            return hub.name if hub else None

        collection = None
        if w.last_mile == "collect":
            collection = {
                "name": w.destination_hub_name,
                "address": w.destination_hub_address,
                "hours": w.destination_hub_hours,
            }
        return {
            "tracking_code": w.tracking_code,
            "origin": w.origin_city_name,
            "destination": w.destination_city_name,
            "stage": w.stage.value if w.stage else None,
            "label": stage_label(w, public=True)
            if order.status not in (S.REFUND_PENDING, S.REFUNDED, S.CANCELLED)
            else "Cancelled",
            "step": stage_step(w),
            "steps": list(WAYBILL_STEPS),
            "eta_from": w.eta_from.isoformat(),
            "eta_to": w.eta_to.isoformat(),
            "eta_text": eta_text(w),
            "last_mile": w.last_mile,
            "collection_point": collection,
            "milestones": [
                {
                    "stage": m.stage.value,
                    "label": stage_label(w, m.stage, public=True),
                    "at": m.at,
                    "place": place(m.hub_id),
                }
                for m in w.milestones
            ],
            "delivered": order.status in (S.DELIVERED, S.COMPLETED),
        }

    # ============================================================================ configuration
    async def get_config(self, principal: Principal) -> WaybillNetwork:
        require(principal, Permission.CONFIG_READ)
        return await self.network()

    async def save_config(self, principal: Principal, network: WaybillNetwork) -> WaybillNetwork:
        require(principal, Permission.CONFIG_WRITE)
        current = await self.network()
        for lane in network.lanes:
            if network.city(lane.origin_city) is None or network.city(lane.destination_city) is None:
                raise ValidationFailed(f"Lane {lane.id} uses an unknown city")
            if network.carrier(lane.carrier_id) is None:
                raise ValidationFailed(f"Lane {lane.id} uses an unknown carrier")
            if set(lane.base_by_size_kobo) != set(network.max_kg_by_size):
                raise ValidationFailed(f"Lane {lane.id} needs a price for every package size")
        for hub in network.hubs:
            if network.city(hub.city) is None:
                raise ValidationFailed(f"Hub {hub.id} is in an unknown city")
        updated = network.model_copy(update={"version": current.version + 1})
        await self.repos.save_waybill_network(updated)
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="config.waybill_network_updated",
            resource_type="config",
            resource_id="logistics",
            details={
                "from_version": current.version,
                "to_version": updated.version,
                "changes": what_changed(current, updated),
            },
        )
        return updated

    # ============================================================================ helpers
    async def _by_code(self, tracking_code: str) -> Order:
        if not re.fullmatch(TRACKING_PATTERN, tracking_code):  # also keeps "/" out of the document path
            raise NotFound("Tracking number not found")
        doc = await self.repos.store.get(self.repos.waybill_code_path(tracking_code))
        order = await self.repos.orders.get(str(doc["order_id"])) if doc else None
        if order is None or order.waybill is None:
            raise NotFound("Tracking number not found")
        return order

    async def _hub_and_waybill(self, hub_id: str, tracking_code: str) -> tuple[Hub, Order]:
        net = await self.network()
        hub = net.hub(hub_id)
        if hub is None:
            raise NotFound("Hub not found")
        return hub, await self._by_code(tracking_code)

    def _hub_item(self, order: Order) -> dict[str, Any]:
        """What hub staff need to handle a package (names and phones to check people; no prices)."""
        w = order.waybill
        assert w is not None
        return {
            "order_id": order.id,
            "tracking_code": w.tracking_code,
            "status": order.status.value,
            "stage": w.stage.value if w.stage else None,
            "label": _hub_label(order),
            "origin": w.origin_city_name,
            "destination": w.destination_city_name,
            "first_mile": w.first_mile,
            "last_mile": w.last_mile,
            "size": w.size.value,
            "weight_kg": w.weight_kg,
            "category": w.category,
            "description": w.description,
            "sender": {"name": w.sender.name, "phone": w.sender.phone},
            "recipient": {"name": w.recipient.name, "phone": w.recipient.phone},
            "carrier": w.carrier_name,
            "trip_reference": w.trip_reference,
            "eta_text": eta_text(w),
            "updated_at": order.updated_at,
        }

    @staticmethod
    def _expect(status: OrderStatus, stages: set[WaybillStage]) -> Callable[[Order], None]:
        def check(o: Order) -> None:
            if o.status != status or o.waybill is None or o.waybill.stage not in stages:
                label = stage_label(o.waybill) if o.waybill else o.status.value
                raise InvalidTransition(f"Waybill is {label.lower()}")

        return check

    @staticmethod
    def _milestone_patch(
        stage: WaybillStage, hub_id: str | None, note: str | None = None
    ) -> Callable[[Order], dict[str, Any]]:
        def patch(o: Order) -> dict[str, Any]:
            assert o.waybill is not None
            w = o.waybill
            milestone = WaybillMilestone(stage=stage, at=utcnow(), hub_id=hub_id, note=note)
            return {
                "waybill": to_doc(
                    w.model_copy(update={"stage": stage, "milestones": [*w.milestones, milestone]})
                )
            }

        return patch

    async def _milestone(
        self,
        order_id: str,
        stage: WaybillStage,
        *,
        hub_id: str | None,
        allowed: set[WaybillStage | None],
        only: Collection[OrderStatus] | None = None,
        note: str | None = None,
        extra: dict[str, Any] | None = None,
        **fields: Any,
    ) -> Order | None:
        """Record progress that doesn't change the order status. Returns None if the waybill isn't in `allowed`
        (so repeated events are harmless), or its order in none of the statuses `only`."""

        def reached(w: WaybillDetails) -> dict[str, Any] | None:
            if w.stage not in allowed:
                return None
            milestone = WaybillMilestone(stage=stage, at=utcnow(), hub_id=hub_id, note=note)
            return {"stage": stage, "milestones": [*w.milestones, milestone], **(extra or {})}

        return await self._change(order_id, reached, only=only, **fields)

    async def _change(
        self,
        order_id: str,
        change: Callable[[WaybillDetails], dict[str, Any] | None],
        *,
        only: Collection[OrderStatus] | None = None,
        **fields: Any,
    ) -> Order | None:
        """`change` gives what to save of the waybill, or None when there is nothing to do; `fields`: of its order."""

        async def fn(tx: Transaction) -> Order | None:
            doc = await tx.get(f"orders/{order_id}")
            order = Order.model_validate(doc) if doc is not None else None
            if order is None or order.waybill is None or (only is not None and order.status not in only):
                return None
            changes = change(order.waybill)
            if changes is None:
                return None
            new_w, now = order.waybill.model_copy(update=changes), utcnow()
            tx.update(f"orders/{order_id}", {"waybill": to_doc(new_w), "updated_at": now, **fields})
            return order.model_copy(update={"waybill": new_w, "updated_at": now, **fields})

        return await self.repos.store.run_transaction(fn)

    async def _deliver(
        self,
        parent: Order,
        *,
        actor: ActorType,
        actor_id: str,
        reason: str | None,
        note: str,
        allowed: set[WaybillStage],
    ) -> Order:
        milestone = self._milestone_patch(
            W.DELIVERED, parent.waybill.destination_hub_id if parent.waybill else None, note
        )
        now = utcnow()
        return await self.orders.transition(
            parent.id,
            S.DELIVERED,
            actor_type=actor,
            actor_id=actor_id,
            reason=reason,
            patch=lambda o: {**milestone(o), "delivered_at": now},
            check=self._expect(S.IN_TRANSIT, allowed),
        )

    async def _start_leg(self, parent: Order, kind: WaybillLegKind) -> Order:
        """Create a rider job for the first or last mile (idempotent: one per waybill and kind) and dispatch it. One that
        was made and not sent on its way goes on from there."""
        w = parent.waybill
        assert w is not None
        net = await self.network()
        cfg = await self.repos.get_pricing_config()
        first = kind == "first_mile"
        hub = net.hub(w.origin_hub_id if first else w.destination_hub_id)
        if hub is None:
            raise NotFound("Hub not found")
        if first:
            pickup = _party_stop(w.sender, w.origin_city_name)
            dropoff = _hub_stop(
                hub, w.origin_city_name, f"Waybill {w.tracking_code}: hand it to the hub staff"
            )
        else:
            pickup = _hub_stop(
                hub, w.destination_city_name, f"Waybill {w.tracking_code}: collect it from the hub staff"
            )
            dropoff = _party_stop(w.recipient, w.destination_city_name)
        leg_id = _leg_id(parent, kind)
        distance = haversine_km(pickup.location, dropoff.location)
        now = utcnow()
        leg = Order(
            id=leg_id,
            short_code=await unused_code(self.repos.orders, "short_code"),
            vertical=Vertical.PARCEL,
            customer_id=parent.customer_id,
            customer_name=parent.customer_name,
            customer_phone=parent.customer_phone,
            restaurant_id=PARCEL_MERCHANT_ID,
            restaurant_name=f"Waybill {w.tracking_code} ({'to' if first else 'from'} the hub)",
            restaurant_location=pickup.location,
            restaurant_address=", ".join(x for x in (pickup.line1, pickup.area, pickup.city) if x),
            status=S.DRAFT,
            fulfillment=Fulfillment.DELIVERY,
            lines=[],
            breakdown=PriceBreakdown(subtotal_kobo=0, total_kobo=0),
            settlement=SettlementTerms(
                commission_bps=0,
                commission_kobo=0,
                rider_pay_kobo=parcel_rider_pay(distance, w.size, cfg),
                restaurant_earning_kobo=0,
            ),
            delivery_address=_address(dropoff, "Hub" if first else f"Recipient: {dropoff.name}"),
            distance_km=round(distance, 3),
            quote_id=parent.quote_id,
            payment=PaymentSummary(provider="internal", status="unpaid"),
            channel=parent.channel,
            parcel=ParcelDetails(
                pickup=pickup,
                dropoff=dropoff,
                size=w.size,
                category=w.category,
                description=w.description or f"Waybill {w.tracking_code}",
                city=w.origin_city if first else w.destination_city,
            ),
            leg_of=parent.id,
            leg_kind=kind,
            created_at=now,
            updated_at=now,
        )
        event = OrderEvent(
            id=uuid.uuid4().hex,
            order_id=leg_id,
            from_status=None,
            to_status=S.DRAFT,
            actor_type=A.SYSTEM,
            actor_id="waybills",
            at=now,
            metadata={"leg_of": parent.id, "leg": kind},
        )
        field = "first_mile_order_id" if first else "last_mile_order_id"

        await self.orders.issue_codes(parent)

        async def fn(tx: Transaction) -> OrderStatus:
            made = await tx.get(f"orders/{leg_id}")
            codes = await tx.get(self.repos.codes_path(leg_id))
            parent_codes = await tx.get(self.repos.codes_path(parent.id)) or {}
            if made is None:
                tx.create(f"orders/{leg_id}", to_doc(leg))
                tx.create(f"order_events/{event.id}", to_doc(event))
                tx.update(f"orders/{parent.id}", {f"waybill.{field}": leg_id})
            if codes is None:
                tx.create(
                    self.repos.codes_path(leg_id),
                    {
                        "order_id": leg_id,
                        "customer_id": parent.customer_id,
                        # The recipient gives the rider the waybill's delivery code (shared by the sender).
                        "delivery_code": parent_codes.get("delivery_code") or new_code(),
                        "pickup_code": new_code(),
                        "attempts": 0,
                        "locked": False,
                    },
                )
            return OrderStatus(made["status"]) if made else S.DRAFT

        if await self.repos.store.run_transaction(fn) != S.DRAFT:
            return await self.orders.get(leg_id)
        at = await self.orders.arrivals.without_rider([leg.model_copy(update={"ready_at": now})], now)
        try:
            return await self.orders.transition(
                leg_id,
                S.READY_FOR_PICKUP,
                actor_type=A.SYSTEM,
                actor_id="waybills",
                patch={"ready_at": now, "estimated_delivery_at": at, "promised_delivery_at": at},
                metadata={"leg_of": parent.id, "leg": kind},
            )
        except InvalidTransition:  # another server was a moment faster
            return await self.orders.get(leg_id)

    async def _notify(self, order: Order, title: str, body: str, *, once: WaybillStage | None = None) -> None:
        await self.notifier.notify_user(
            order.customer_id,
            title,
            body,
            {"order_id": order.id},
            kind=Notice.ORDER,
            once=f"{order.id}:waybill:{once.value}" if once else None,
        )


def _leg_id(parent: Order, kind: WaybillLegKind) -> str:
    return f"{parent.id}-{'fm' if kind == 'first_mile' else 'lm'}"
