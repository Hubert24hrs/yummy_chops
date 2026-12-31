"""Package Delivery (courier) quotes.

A parcel is an order with `vertical=parcel` and no merchant: the pickup point takes the merchant's place
(`restaurant_location`/`restaurant_address`) so dispatch, the rider app, tracking and the ledger work unchanged.
Prices come only from `domain.pricing.compute_parcel_price`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from ..domain.geo import haversine_km
from ..domain.models import ParcelDetails, ParcelQuote, ParcelQuoteRequest, ParcelStop
from ..domain.people import international
from ..domain.pricing import (
    PricingConfig,
    PricingResult,
    compute_parcel_price,
    parcel_minutes,
    ride_minutes,
)
from ..errors import NotFound, OutOfDeliveryArea, ValidationFailed
from ..maps import MapsService, RouteEstimate
from ..repositories import Repositories
from ..security.rbac import Principal

LAGOS_TZ = ZoneInfo("Africa/Lagos")
MIN_SCHEDULE_LEAD = timedelta(minutes=30)
MAX_SCHEDULE_AHEAD = timedelta(days=7)
PICKUP_HOURS = (7, 21)  # scheduled pickups between 07:00 and 21:00 Lagos time


def refuse_cash_on_delivery(amount_kobo: int | None) -> None:
    """Riders never handle money (ADR-0038). An app from before that may still ask for it."""
    if amount_kobo:
        raise ValidationFailed(
            "Riders do not collect money from your buyer. Ask your buyer to pay you directly."
        )


def reachable(who: str, phone: str) -> None:
    """The rider calls this number at the door. One that nobody can call is found now, not then."""
    if international(phone) is None:
        raise ValidationFailed(
            f"Check the {who}'s phone number: write it like 0803 000 0000", details={"field": f"{who}.phone"}
        )


def _street(stop: ParcelStop) -> str:
    """The street address without its spacing, punctuation and capitals."""
    return "".join(c for c in stop.line1.casefold() if c.isalnum())


class ParcelService:
    def __init__(
        self, repos: Repositories, *, ttl_seconds: int = 900, maps: MapsService | None = None
    ) -> None:
        self.repos = repos
        self.ttl = timedelta(seconds=ttl_seconds)
        self.maps = maps or MapsService(None)

    @staticmethod
    def _city(cfg: PricingConfig, req: ParcelQuoteRequest) -> tuple[str, int]:
        """Both stops must be inside one city we serve. Returns (city id, surge bps of the pickup zone)."""
        pickup_zone = cfg.zone_for(req.pickup.location)
        dropoff_zone = cfg.zone_for(req.dropoff.location)
        if pickup_zone is None or dropoff_zone is None:
            raise OutOfDeliveryArea("We deliver packages within Lagos and Enugu for now")
        if pickup_zone.city != dropoff_zone.city:
            raise OutOfDeliveryArea(
                "Pickup and drop-off are in different cities: book an Interstate waybill instead.",
                details={"pickup_city": pickup_zone.city, "dropoff_city": dropoff_zone.city},
            )
        return pickup_zone.city, pickup_zone.surge_bps

    @staticmethod
    def _check_schedule(scheduled_for: datetime | None, now: datetime) -> datetime | None:
        if scheduled_for is None:
            return None
        sched = scheduled_for if scheduled_for.tzinfo else scheduled_for.replace(tzinfo=UTC)
        if sched < now + MIN_SCHEDULE_LEAD or sched > now + MAX_SCHEDULE_AHEAD:
            raise ValidationFailed("Scheduled pickups must be between 30 minutes and 7 days ahead")
        local = sched.astimezone(LAGOS_TZ)
        if not (PICKUP_HOURS[0] <= local.hour < PICKUP_HOURS[1]):
            raise ValidationFailed("Scheduled pickups run from 7am to 9pm")
        return sched

    async def price(
        self, req: ParcelQuoteRequest, *, now: datetime | None = None, route: RouteEstimate | None = None
    ) -> tuple[PricingResult, ParcelDetails, float, datetime | None, PricingConfig, RouteEstimate]:
        """Validate and price a parcel request against the live pricing config.

        Priced on the road route (Google Routes when configured, else the estimate); pass `route` to re-price
        a quote on the same kilometres.
        """
        now = now or datetime.now(UTC)
        reachable("sender", req.pickup.phone)
        reachable("recipient", req.dropoff.phone)
        cfg = await self.repos.get_pricing_config()
        city, surge = self._city(cfg, req)
        sched = self._check_schedule(req.scheduled_for, now)
        distance = haversine_km(req.pickup.location, req.dropoff.location)
        # Two homes in one neighbourhood can share a pin (its centre): only the same street address is refused.
        if distance < 0.2 and _street(req.pickup) == _street(req.dropoff):
            raise ValidationFailed("Pickup and drop-off are the same address")
        if route is None:
            route = await self.maps.route(req.pickup.location, req.dropoff.location, cfg)
        result = compute_parcel_price(
            distance_km=distance,
            size=req.size,
            cfg=cfg,
            surge_bps=surge,
            measured_road_km=route.distance_km if route.source == "google" else None,
        )
        details = ParcelDetails(
            pickup=req.pickup,
            dropoff=req.dropoff,
            size=req.size,
            category=req.category,
            description=req.description.strip(),
            declared_value_kobo=req.declared_value_kobo,
            city=city,
        )
        return result, details, distance, sched, cfg, route

    async def create_quote(self, principal: Principal, req: ParcelQuoteRequest) -> ParcelQuote:
        refuse_cash_on_delivery(req.cod_amount_kobo)
        now = datetime.now(UTC)
        result, details, distance, sched, cfg, route = await self.price(req, now=now)
        measured = route.duration_minutes if route.source == "google" else None
        eta = parcel_minutes(distance, cfg, travel_minutes=measured)
        quote = ParcelQuote(
            id=uuid.uuid4().hex,
            customer_id=principal.uid,
            details=details,
            breakdown=result.breakdown,
            settlement=result.settlement,
            distance_km=round(distance, 3),
            road_distance_km=route.distance_km,
            route_source=route.source,
            eta_minutes=eta,
            travel_minutes=ride_minutes(distance, cfg, measured=measured),
            estimated_delivery_at=(sched or now) + timedelta(minutes=eta),
            scheduled_for=sched,
            pricing_version=cfg.version,
            created_at=now,
            expires_at=now + self.ttl,
        )
        await self.repos.parcel_quotes.create(quote)
        return quote

    async def get_quote(self, principal: Principal, quote_id: str) -> ParcelQuote:
        quote = await self.repos.parcel_quotes.get(quote_id)
        if quote is None or quote.customer_id != principal.uid:
            raise NotFound("Quote not found")
        return quote
