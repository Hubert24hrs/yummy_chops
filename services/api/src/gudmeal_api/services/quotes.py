"""Server-side price quotes. Orders can only be created from a valid, unexpired quote."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta

from ..domain.allergens import found_in
from ..domain.geo import haversine_km
from ..domain.growth import REFERRAL_PATTERN, PlusConfig, membership_active, normalise_code
from ..domain.hours import is_open, scheduled_start
from ..domain.models import (
    CartLine,
    CustomerProfile,
    Fulfillment,
    MenuItem,
    OptionGroup,
    Order,
    Quote,
    QuoteRequest,
    Restaurant,
    RestaurantStatus,
    Vertical,
    Voucher,
)
from ..domain.pricing import (
    PricingConfig,
    PricingResult,
    compute_price,
    estimate_minutes,
    menu_fingerprint,
    price_line,
    ride_minutes,
    still_sold,
    too_few,
)
from ..domain.wording import at_time
from ..errors import (
    ItemUnavailable,
    NoLongerAvailable,
    NotFound,
    OutOfDeliveryArea,
    RestaurantUnavailable,
    ValidationFailed,
    VoucherInvalid,
)
from ..maps import MapsService, RouteEstimate
from ..maps.models import shop_delivers_to
from ..repositories import Repositories
from ..security.rbac import Principal
from .newcomers import counts_once, ensure_theirs
from .switches import PHARMACIES, Switches

MAX_SCHEDULE_AHEAD = timedelta(days=7)
MIN_SCHEDULE_LEAD = timedelta(minutes=30)


def quoted_route(quote: Quote) -> RouteEstimate | None:
    """The road route a quote was priced on, so re-validation prices the same kilometres."""
    if quote.distance_km is None:
        return None
    return RouteEstimate(
        distance_km=quote.road_distance_km if quote.road_distance_km is not None else 0.0,
        duration_minutes=0,
        source=quote.route_source or "estimate",  # quotes from before Maps were estimates
    )


def measured_ride(route: RouteEstimate | None) -> int | None:
    """The minutes of a way that was measured on the road (a quote's own way, used again, has none)."""
    if route is None or route.source != "google" or not route.duration_minutes:
        return None
    return route.duration_minutes


def starts_on(shop: Restaurant, wanted: datetime, lead: timedelta, now: datetime) -> datetime:
    """When a shop starts on an order for later: not before it opens, and not while it is paused."""
    return scheduled_start(shop.opening_hours, wanted, lead, max(now, shop.paused_until or now))


def ensure_offers(shop: Restaurant, fulfillment: Fulfillment) -> None:
    """Refuses a way to get an order that the shop does not have."""
    if fulfillment == Fulfillment.DELIVERY and not shop.supports_delivery:
        raise RestaurantUnavailable(f"{shop.name} does not offer delivery")
    if fulfillment == Fulfillment.PICKUP and not shop.supports_pickup:
        raise RestaurantUnavailable(f"{shop.name} does not offer pickup")


class QuoteService:
    def __init__(
        self,
        repos: Repositories,
        switches: Switches,
        *,
        ttl_seconds: int = 600,
        maps: MapsService | None = None,
    ) -> None:
        self.repos = repos
        self.switches = switches
        self.ttl = timedelta(seconds=ttl_seconds)
        self.maps = maps or MapsService(None)

    async def _voucher(
        self, code: str | None, customer_id: str, numbers: Sequence[str | None], *, placing: bool
    ) -> Voucher | None:
        if not code:
            return None
        voucher = await self.repos.vouchers.get(code.strip().upper())
        if voucher is None:
            await self._maybe_an_invitation(code)
        if voucher is None or (voucher.customer_id is not None and voucher.customer_id != customer_id):
            raise VoucherInvalid("Voucher code not recognised")  # personal vouchers belong to one account
        used = await self.repos.store.get(f"vouchers/{voucher.code}/redemptions/{customer_id}")
        if used and int(used.get("count", 0)) >= voucher.per_customer_limit:
            # A voucher is counted when its order is created and given back if that order is never paid.
            held = await self.repos.orders.get_many(list(used.get("order_ids", [])))
            if any(o.status.value in ("draft", "pending_payment") for o in held.values()):
                raise VoucherInvalid(
                    "This voucher is on an order you have not paid for yet. "
                    "Pay for that order or cancel it, then use the voucher again."
                )
            raise VoucherInvalid("You have already used this voucher")
        if counts_once(voucher):
            if placing and not any(numbers):  # an order that is collected needs none otherwise
                raise VoucherInvalid("Add your phone number to use this voucher")
            times = int(used.get("count", 0)) if used else 0
            await ensure_theirs(self.repos, voucher, customer_id, numbers, used=times)
        return voucher

    async def _maybe_an_invitation(self, code: str) -> None:
        """New customers type a friend's code here: it is their first order, and this is the only field for a code."""
        code = normalise_code(code)
        if (
            not re.match(REFERRAL_PATTERN, code)
            or not (await self.repos.get_growth_config()).referrals_enabled
        ):
            return
        if await self.repos.store.get(f"referral_codes/{code}") is not None:
            raise VoucherInvalid(
                "This is a friend's invitation code, for new customers. Enter it in your Profile, under “Yummy points and "
                "invite friends”: you get a voucher for it.",
                details={"invitation": code},
            )

    async def plus_for(
        self, customer_id: str, vertical: str, cfg: PricingConfig, now: datetime
    ) -> PlusConfig | None:
        """The Plus plan when this customer is a member and the service qualifies for member benefits."""
        plan = cfg.plus
        if not plan.enabled or vertical not in plan.verticals:
            return None
        membership = await self.repos.memberships.get(customer_id)
        return plan if membership_active(membership, now) else None

    def _check_availability(
        self,
        restaurant: Restaurant,
        fulfillment: Fulfillment,
        scheduled_for: datetime | None,
        now: datetime,
    ) -> datetime:
        if restaurant.status != RestaurantStatus.ACTIVE:
            raise RestaurantUnavailable("This shop is not available")
        later = scheduled_for
        if later is not None and later.tzinfo is None:
            later = later.replace(tzinfo=UTC)
        back = restaurant.paused_until
        over_by_then = back is not None and later is not None and later >= back + MIN_SCHEDULE_LEAD
        if not restaurant.is_accepting_orders and not over_by_then:
            raise RestaurantUnavailable(
                f"{restaurant.name} is not taking orders right now."
                + (f" It takes them again {at_time(back, now)}." if back else "")
            )
        ensure_offers(restaurant, fulfillment)
        target = now
        if later is not None:
            if later < now + MIN_SCHEDULE_LEAD or later > now + MAX_SCHEDULE_AHEAD:
                raise ValidationFailed("Scheduled orders must be between 30 minutes and 7 days ahead")
            target = later
        if not is_open(restaurant.opening_hours, target):
            raise RestaurantUnavailable(
                f"{restaurant.name} is closed at the requested time", details={"restaurant_id": restaurant.id}
            )
        return target

    async def check_still_there(self, order: Order) -> None:
        """An order is paid some time after it was made, or a day later from a page left open. The shop must still take it,
        and still have everything in it: nobody pays for what they cannot get."""
        now = datetime.now(UTC)
        shop = await self.repos.restaurants.get(order.restaurant_id)
        later, at = order.scheduled_for, now
        if later is not None and later < now + MIN_SCHEDULE_LEAD:
            # Its time is nearly here: like an order for now, from a shop that has to be open by then.
            later, at = None, max(now, later)
        try:
            if shop is None:
                raise RestaurantUnavailable("This shop is not available")
            self._check_availability(shop, order.fulfillment, later, at)
        except RestaurantUnavailable as exc:
            raise NoLongerAvailable(exc.message, details={"items": []}) from exc
        items = await self.repos.items.get_many([line.item_id for line in order.lines])
        chosen = {s.group_id for line in order.lines for s in line.selections}
        groups = await self.repos.option_groups.get_many(sorted(chosen)) if chosen else {}
        gone = [x.name for x in order.lines if not still_sold(x, items.get(x.item_id), groups)]
        if gone:
            names = " and ".join(filter(None, (", ".join(gone[:-1]), gone[-1])))
            raise NoLongerAvailable(
                f"{names} {'is' if len(gone) == 1 else 'are'} sold out at {shop.name} now. Please order again without "
                f"{'it' if len(gone) == 1 else 'them'}.",
                details={"items": gone},
            )
        if few := too_few(order.lines, items):
            left = ", ".join(f"{item.stock_left} of {item.name}" for item in few)
            raise NoLongerAvailable(
                f"{shop.name} has only {left} left now. Please order again with fewer.",
                details={"items": [item.name for item in few]},
            )

    async def again(self, order: Order) -> tuple[list[CartLine], list[str]]:
        """What an old order had and the shop still sells, as it was chosen then, and the names of the rest."""
        shop = await self.repos.restaurants.get(order.restaurant_id)
        items = await self.repos.items.get_many([line.item_id for line in order.lines])
        wanted_groups = sorted({g for item in items.values() for g in item.option_group_ids})
        groups = await self.repos.option_groups.get_many(wanted_groups) if wanted_groups else {}
        lines: list[CartLine] = []
        missing: list[str] = []
        for old in order.lines:
            line = CartLine(
                item_id=old.item_id, quantity=old.quantity, selections=old.selections, notes=old.notes
            )
            item = items.get(old.item_id)
            sold = shop is not None and item is not None and item.restaurant_id == shop.menu_id
            try:
                if item is None or not sold or item.requires_prescription:
                    raise ItemUnavailable(old.name)
                price_line(line, item, groups)  # a choice may be gone, or a new one asked for
            except (ItemUnavailable, ValidationFailed):
                there = sold and item is not None and item.is_active and item.is_available
                only_a_choice = there and not item.requires_prescription
                missing.append(f"{old.name} as you had it" if only_a_choice else old.name)
            else:
                lines.append(line)
        return lines, missing

    async def price_request(
        self,
        req: QuoteRequest,
        *,
        customer_id: str,
        numbers: Sequence[str | None] = (),
        placing: bool = False,
        now: datetime | None = None,
        route: RouteEstimate | None = None,
    ) -> tuple[Restaurant, PricingResult, list, float | None, int, datetime, RouteEstimate | None]:
        """Validate and price a request against live catalog data (used for quotes and re-validation).

        Delivery is priced on the road route: measured by Google Routes when Maps is configured, otherwise
        the straight line x road factor estimate. Pass `route` to re-price a quote on the same kilometres.
        `numbers`: the customer's phone numbers, as far as they are known; `placing`: this price is being ordered now.
        """
        now = now or datetime.now(UTC)
        restaurant = await self.repos.restaurants.get(req.restaurant_id)
        if restaurant is None:
            raise NotFound("Shop not found")
        if restaurant.vertical == Vertical.PHARMACY and not await self.switches.on(PHARMACIES):
            raise RestaurantUnavailable("Pharmacies are not open on Yummy Chops yet")
        target = self._check_availability(restaurant, req.fulfillment, req.scheduled_for, now)

        item_ids = [ln.item_id for ln in req.lines]
        items = await self.repos.items.get_many(item_ids)
        for line in req.lines:
            item = items.get(line.item_id)
            if (
                item is None or item.restaurant_id != restaurant.menu_id
            ):  # branches sell the main branch's menu
                raise ItemUnavailable(
                    "An item in your cart is no longer on the menu", details={"item_id": line.item_id}
                )
            if item.requires_prescription:
                # Yummy Chops delivers over-the-counter products only (ADR-0018).
                raise ItemUnavailable(
                    f"{item.name} needs a prescription and cannot be ordered online",
                    details={"item_id": line.item_id, "reason": "prescription_required"},
                )
        group_ids = sorted({g for i in items.values() for g in i.option_group_ids})
        groups: dict[str, OptionGroup] = await self.repos.option_groups.get_many(group_ids)
        priced = [price_line(line, items[line.item_id], groups) for line in req.lines]
        for item in too_few(req.lines, items):
            raise ItemUnavailable(
                f"Only {item.stock_left} left of {item.name}",
                details={"item_id": item.id, "left": item.stock_left},
            )

        distance: float | None = None
        surge = 10_000
        cfg = await self.repos.get_pricing_config()
        if req.fulfillment == Fulfillment.DELIVERY:
            assert req.delivery_address is not None
            distance = haversine_km(restaurant.location, req.delivery_address.location)
            if not shop_delivers_to(
                restaurant.location, restaurant.delivery_radius_km, req.delivery_address.location
            ):
                raise OutOfDeliveryArea(
                    f"{restaurant.name} does not deliver to this address",
                    details={"distance_km": round(distance, 2), "radius_km": restaurant.delivery_radius_km},
                )
            zone = cfg.zone_for(req.delivery_address.location)
            if cfg.zones and zone is None:
                raise OutOfDeliveryArea("We don't deliver to this area yet")
            surge = zone.surge_bps if zone else 10_000
            if route is None:
                route = await self.maps.route(restaurant.location, req.delivery_address.location, cfg)
        else:
            route = None
        measured = route is not None and route.source == "google"

        voucher = await self._voucher(req.voucher_code, customer_id, numbers, placing=placing)
        plus = await self.plus_for(customer_id, restaurant.vertical.value, cfg, now)
        result = compute_price(
            lines=priced,
            restaurant=restaurant,
            fulfillment=req.fulfillment,
            distance_km=distance,
            cfg=cfg,
            surge_bps=surge,
            voucher=voucher,
            now=now,
            measured_road_km=route.distance_km if measured and route else None,
            plus=plus,
        )
        prep = max([restaurant.expected_prep_minutes] + [items[i].prep_minutes or 0 for i in item_ids])
        travel = measured_ride(route)
        eta = (
            estimate_minutes(prep, distance, cfg, travel_minutes=travel)
            if req.fulfillment == Fulfillment.DELIVERY
            else prep
        )
        return restaurant, result, priced, distance, eta, target, route

    async def create_quote(self, principal: Principal, req: QuoteRequest) -> Quote:
        now = datetime.now(UTC)
        # Only their own number: with one that they type, anybody could ask here who has ordered before. The order looks at it.
        restaurant, result, priced, distance, eta, target, route = await self.price_request(
            req, customer_id=principal.uid, numbers=[principal.phone], now=now
        )
        cfg = await self.repos.get_pricing_config()
        profile = await self.repos.customers.get(principal.uid)
        items = await self.repos.items.get_many([line.item_id for line in req.lines])
        warned = self.allergies(profile, items.values(), restaurant.vertical)
        lead = timedelta(minutes=eta)
        start = now if req.scheduled_for is None else starts_on(restaurant, target, lead, now)
        quote = Quote(
            id=uuid.uuid4().hex,
            customer_id=principal.uid,
            vertical=restaurant.vertical,
            restaurant_id=restaurant.id,
            restaurant_name=restaurant.name,
            lines=priced,
            breakdown=result.breakdown,
            settlement=result.settlement,
            fulfillment=req.fulfillment,
            delivery_address=req.delivery_address,
            distance_km=round(distance, 3) if distance is not None else None,
            road_distance_km=route.distance_km if route else None,
            route_source=route.source if route else None,
            eta_minutes=eta,
            travel_minutes=None
            if distance is None
            else ride_minutes(distance, cfg, measured=measured_ride(route)),
            estimated_delivery_at=max(target, start + lead),
            scheduled_for=req.scheduled_for,
            pricing_version=cfg.version,
            menu_fingerprint=menu_fingerprint(priced),
            created_at=now,
            expires_at=now + self.ttl,
            allergy_warnings=[{"item": items[i].name, "allergies": words} for i, words in warned.items()],
            if_unavailable=req.if_unavailable or (profile.if_unavailable if profile else "ask"),
        )
        await self.repos.quotes.create(quote)
        return quote

    @staticmethod
    def allergies(
        profile: CustomerProfile | None, items: Iterable[MenuItem], vertical: Vertical
    ) -> dict[str, list[str]]:
        """The items with something this customer told us they are allergic to, by id, and what: in their own words."""
        if profile is None or not profile.allergens:
            return {}
        food = vertical in (Vertical.FOOD, Vertical.GROCERY, Vertical.MARKET)
        found = {i.id: found_in(profile.allergens, i, read_text=food) for i in items}
        return {item_id: words for item_id, words in found.items() if words}

    async def get_quote(self, principal: Principal, quote_id: str) -> Quote:
        quote = await self.repos.quotes.get(quote_id)
        if quote is None or quote.customer_id != principal.uid:
            raise NotFound("Quote not found")
        return quote
