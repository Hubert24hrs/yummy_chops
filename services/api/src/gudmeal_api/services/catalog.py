"""Merchant discovery (restaurants, shops, pharmacies, markets), menus, search and partner menu management."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from ..domain.catalog_groups import CATEGORIES_BY_VERTICAL, PROMOTIONS, category_matches, find_category
from ..domain.cities import CITIES
from ..domain.geo import GeoPoint, geohash_encode, haversine_km
from ..domain.growth import GROUP_SHOPS
from ..domain.hours import OpeningHours, SoldOutFor, availability, is_open, known_zone, opening
from ..domain.models import (
    MERCHANT_VERTICALS,
    ItemKind,
    MenuCategory,
    MenuItem,
    OptionChoice,
    OptionGroup,
    Restaurant,
    RestaurantStatus,
    Vertical,
    Voucher,
)
from ..domain.people import OptionalPhone
from ..domain.pricing import PricingConfig, delivery_fee, estimate_minutes
from ..domain.search import WORDS_VERSION, query_tokens, search_keywords, shop_matches, words_of
from ..errors import NotFound, PermissionDenied, ValidationFailed
from ..ledger.audit import AuditLog
from ..maps.models import CITY_RADIUS_KM as CITY_WIDE_KM
from ..maps.models import shop_delivers_to
from ..repositories import Repositories, Transaction, to_doc
from ..security.rbac import Principal, require_restaurant
from .limits import OperationsLimits
from .switches import PHARMACIES, Switches

Sort = Literal["recommended", "distance", "rating", "delivery_fee", "eta"]


def slugify(text: str) -> str:
    slug = "-".join(w for w in words_of(text) if w.isascii())
    return slug[:60] or "restaurant"


#: The merchant services in the order the apps show them: id, name, one-line description.
MERCHANT_SERVICES: tuple[tuple[Vertical, str, str], ...] = (
    (Vertical.FOOD, "Order Food", "Restaurants, local dishes, snacks and drinks"),
    (Vertical.PHARMACY, "Pharmacy", "Over-the-counter medicines, vitamins, first aid and personal care"),
    (Vertical.BEAUTY, "Beauty & Skin Care", "Skincare, hair care, make-up and fragrance from partner shops"),
    (
        Vertical.GROCERY,
        "Shop & Groceries",
        "Supermarkets and convenience stores: drinks, food cupboard, household",
    ),
    (
        Vertical.MARKET,
        "Buy Foodstuff",
        "Rice, beans, garri, yam, pepper and more, bought fresh for you at the market",
    ),
)
MERCHANT_BADGES: dict[Vertical, str] = {Vertical.MARKET: "Shopper"}


class PromoBadge(BaseModel):
    code: str
    label: str
    min_subtotal_kobo: int = 0  # what the order has to come to, before delivery and fees


class RestaurantCard(BaseModel):
    id: str
    vertical: str = "food"
    city: str = "lagos"
    name: str
    slug: str
    description: str
    cuisines: list[str]
    tags: list[str]
    image_url: str | None
    cover_url: str | None
    area: str
    rating: float
    rating_count: int
    price_level: int
    is_open: bool
    is_accepting_orders: bool
    paused_until: datetime | None = None
    is_featured: bool
    next_opening_at: datetime | None = None
    distance_km: float | None = None
    eta_minutes: int | None = None
    delivery_fee_kobo: int | None = None
    min_order_kobo: int
    supports_delivery: bool
    supports_pickup: bool
    delivers_to_location: bool | None = None
    promotions: list[PromoBadge] = Field(default_factory=list)
    location: GeoPoint | None = None  # the shop's public pin (for maps)
    badge: str | None = None  # e.g. "Shopper" on a market: someone buys the items for the customer


class MenuSection(BaseModel):
    category: MenuCategory
    items: list[MenuItem]


class RestaurantDetail(BaseModel):
    restaurant: RestaurantCard
    address: str
    location: GeoPoint
    opening_hours: OpeningHours
    avg_prep_minutes: int
    sections: list[MenuSection]
    option_groups: dict[str, OptionGroup]
    group_orders: bool  # friends can order together here (our team can switch that off)


class ItemInput(BaseModel):
    category_id: str
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=400)
    price_kobo: int = Field(gt=0, le=100_000_000)
    image_url: str | None = Field(default=None, max_length=500)
    kind: ItemKind = ItemKind.MAIN
    tags: list[str] = Field(default_factory=list, max_length=15)
    dietary: list[str] = Field(default_factory=list, max_length=10)
    allergens: list[str] = Field(default_factory=list, max_length=15)
    serves: int = Field(default=1, ge=1, le=20)
    spice_level: int = Field(default=0, ge=0, le=3)
    option_group_ids: list[str] = Field(default_factory=list, max_length=10)
    prep_minutes: int | None = Field(default=None, ge=1, le=180)
    is_available: bool = True
    stock_left: int | None = Field(default=None, ge=0, le=100_000)  # for a shop that counts what it has
    position: int = 0
    # Products (shops, pharmacies, markets): the size or measure, the brand, and a picture placeholder.
    unit_label: str | None = Field(default=None, max_length=30)
    brand: str | None = Field(default=None, max_length=40)
    emoji: str | None = Field(default=None, max_length=8)
    requires_prescription: bool = False  # hidden from customers and never sold (over-the-counter only)


class OptionGroupInput(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    min_select: int = Field(default=0, ge=0, le=20)
    max_select: int = Field(default=1, ge=1, le=20)
    choices: list[OptionChoice] = Field(min_length=1, max_length=30)


class RestaurantSettingsInput(BaseModel):
    description: str | None = Field(default=None, max_length=500)
    is_accepting_orders: bool | None = None
    price_level: int | None = Field(default=None, ge=1, le=4)
    avg_prep_minutes: int | None = Field(default=None, ge=1, le=180)
    opening_hours: OpeningHours | None = None
    min_order_kobo: int | None = Field(default=None, ge=0)
    supports_pickup: bool | None = None
    supports_delivery: bool | None = None
    image_url: str | None = Field(default=None, max_length=500)
    cover_url: str | None = Field(default=None, max_length=500)
    phone: OptionalPhone = Field(default=None, max_length=20)

    @field_validator("opening_hours")
    @classmethod
    def _known_time_zone(cls, v: OpeningHours | None) -> OpeningHours | None:
        if v is not None and known_zone(v.timezone) is None:
            raise ValueError('Unknown time zone: use a name such as "Africa/Lagos"')
        return v


class CatalogService:
    def __init__(
        self, repos: Repositories, switches: Switches, limits: OperationsLimits, audit: AuditLog
    ) -> None:
        self.repos = repos
        self.switches = switches
        self.limits = limits
        self.audit = audit

    # ---------------------------------------------------------------- discovery ----------------
    async def _active_promotions(
        self, now: datetime, restaurant_id: str | None = None
    ) -> dict[str, list[PromoBadge]]:
        """Merchant-specific vouchers that a customer can use right now, keyed by merchant id. Only vouchers tied
        to a merchant are read (one merchant's when `restaurant_id` is given), never every customer's personal
        reward vouchers."""
        tied = ("restaurant_id", "==", restaurant_id) if restaurant_id else ("restaurant_id", "!=", None)
        promos: dict[str, list[PromoBadge]] = {}
        for v in await self.repos.vouchers.find(where=[tied]):
            if not _voucher_live(v, now) or not v.restaurant_id or v.customer_id:
                continue
            promos.setdefault(v.restaurant_id, []).append(
                PromoBadge(code=v.code, label=v.description or v.code, min_subtotal_kobo=v.min_subtotal_kobo)
            )
        return promos

    async def _card(
        self,
        r: Restaurant,
        location: GeoPoint | None,
        now: datetime,
        promotions: dict[str, list[PromoBadge]] | None = None,
        cfg: PricingConfig | None = None,
    ) -> RestaurantCard:
        """`promotions` and `cfg` (the pricing configuration) are passed by pages that show many cards, so each
        is read once per request, not once per card."""
        if promotions is None:
            promotions = await self._active_promotions(now, r.id)
        card = RestaurantCard(
            id=r.id,
            vertical=r.vertical.value,
            city=r.city,
            name=r.name,
            slug=r.slug,
            description=r.description,
            cuisines=r.cuisines,
            tags=r.tags,
            image_url=r.image_url,
            cover_url=r.cover_url,
            area=r.area,
            location=r.location,
            rating=r.rating,
            rating_count=r.rating_count,
            price_level=r.price_level,
            is_accepting_orders=r.is_accepting_orders,
            paused_until=r.paused_until,
            is_featured=r.is_featured,
            **opening(r.opening_hours, now),
            min_order_kobo=r.min_order_kobo,
            supports_delivery=r.supports_delivery,
            supports_pickup=r.supports_pickup,
            promotions=promotions.get(r.id, []),
            badge=MERCHANT_BADGES.get(r.vertical),
        )
        if location is not None:
            cfg = cfg or await self.repos.get_pricing_config()
            distance = haversine_km(r.location, location)
            zone = cfg.zone_for(location)
            card.distance_km = round(distance, 2)
            card.delivers_to_location = r.supports_delivery and shop_delivers_to(
                r.location, r.delivery_radius_km, location
            )
            card.eta_minutes = estimate_minutes(r.expected_prep_minutes, distance, cfg)
            if card.delivers_to_location:
                card.delivery_fee_kobo = delivery_fee(distance, cfg, zone.surge_bps if zone else 10_000)
        return card

    async def _unreliable(self) -> frozenset[str]:
        """Shops that come after others which are as near. Nobody, unless the team has switched this on."""
        rules = (await self.limits.get()).reliability
        if not rules.affects_listing:
            return frozenset()
        records = await self.repos.shop_records.find()
        return frozenset(r.id for r in records if r.score is not None and r.score < rules.low_score)

    async def list_restaurants(
        self,
        *,
        location: GeoPoint | None = None,
        cuisine: str | None = None,
        query: str | None = None,
        open_now: bool = False,
        sort: Sort = "recommended",
        limit: int = 50,
        vertical: str | None = Vertical.FOOD.value,
        city: str | None = None,
        category: str | None = None,
        pickup_only: bool = False,
        min_rating: float | None = None,
        price_levels: Collection[int] = (),
        max_km: float | None = None,
        max_minutes: int | None = None,
        ids: Collection[str] | None = None,
    ) -> list[RestaurantCard]:
        """List merchants. `vertical=None` lists every service; `category` is a browse-category id. `ids`: only these
        (somebody's favourites). How far and how long are only known, and only asked for, with a location."""
        now = datetime.now(UTC)
        if vertical is not None and vertical not in {v.value for v in Vertical}:
            raise ValidationFailed("Unknown service", details={"vertical": vertical})
        if city is not None and city not in CITIES:
            raise ValidationFailed("We don't operate in that city yet", details={"city": city})
        browse = None
        if category:
            browse = find_category(vertical or Vertical.FOOD.value, category)
            if browse is None:
                raise ValidationFailed("Unknown category", details={"category": category})
        restaurants = await self.open_to_customers()
        promotions = await self._active_promotions(now)
        cfg = await self.repos.get_pricing_config() if location is not None else None
        cards: list[RestaurantCard] = []
        branch_of: dict[str, tuple[str, bool]] = {}  # card id -> (business, is the main branch)
        q = (query or "").lower().strip()
        for r in restaurants:
            if ids is not None and r.id not in ids:
                continue
            if vertical is not None and r.vertical.value != vertical:
                continue
            if city is not None and r.city != city:
                continue
            if price_levels and r.price_level not in price_levels:
                continue
            if min_rating is not None and (not r.rating_count or r.rating < min_rating):
                continue
            if browse is not None:
                if browse.id == PROMOTIONS:
                    if r.id not in promotions:
                        continue
                elif not category_matches(browse, r.cuisines):
                    continue
            if pickup_only and not r.supports_pickup:
                continue
            if cuisine and cuisine.lower() not in {c.lower() for c in r.cuisines}:
                continue
            if q and q not in r.name.lower() and not shop_matches(q, r.name, r.area, *r.cuisines, *r.tags):
                continue
            card = await self._card(r, location, now, promotions, cfg)
            if open_now and not (card.is_open and card.is_accepting_orders):  # open, but it has paused
                continue
            if location is not None and card.distance_km is not None:
                if card.distance_km > min(max_km or CITY_WIDE_KM, CITY_WIDE_KM):
                    continue
                if max_minutes is not None and (card.eta_minutes or 0) > max_minutes:
                    continue
            cards.append(card)
            if r.business_id and ids is None:  # a favourite branch is that branch
                branch_of[r.id] = (r.business_id, r.menu_restaurant_id is None)
        cards = one_branch_each(cards, branch_of)
        unreliable = await self._unreliable() if sort == "recommended" else frozenset()

        def rec_key(c: RestaurantCard) -> tuple[Any, ...]:
            # Nearest first when the customer's location is known (owner, 2026-11-26): open shops before closed
            # ones, then by distance in half-kilometre steps, then featured and rating among shops that close.
            near = round((c.distance_km or 0) * 2) / 2 if location is not None else 0
            return (
                not (c.is_open and c.is_accepting_orders),
                near,
                c.id in unreliable,
                not c.is_featured,
                -(c.rating * min(1.0, c.rating_count / 50)),
                c.distance_km or 0,
            )

        keys = {
            "recommended": rec_key,
            "distance": lambda c: (c.distance_km is None, c.distance_km or 0),
            "rating": lambda c: (-c.rating, -c.rating_count),
            "delivery_fee": lambda c: (c.delivery_fee_kobo is None, c.delivery_fee_kobo or 0),
            "eta": lambda c: (not (c.is_open and c.is_accepting_orders), c.eta_minutes or 0),
        }
        cards.sort(key=keys[sort])
        return cards[: max(1, min(limit, 100))]

    async def open_to_customers(self) -> list[Restaurant]:
        """The shops customers can see and order from: active, and of a kind that is open (`services/switches.py`)."""
        active = await self.repos.restaurants.find(where=[("status", "==", RestaurantStatus.ACTIVE.value)])
        if await self.switches.on(PHARMACIES):
            return active
        return [r for r in active if r.vertical != Vertical.PHARMACY]

    async def get_restaurant(self, restaurant_id: str, *, include_inactive: bool = False) -> Restaurant:
        r = await self.repos.restaurants.get(restaurant_id)
        if r is None or (r.status != RestaurantStatus.ACTIVE and not include_inactive):
            raise NotFound("Shop not found")
        if (
            r.vertical == Vertical.PHARMACY
            and not include_inactive
            and not await self.switches.on(PHARMACIES)
        ):
            raise NotFound("Shop not found")
        return r

    async def get_restaurant_detail(
        self, restaurant_id: str, *, location: GeoPoint | None = None, include_unavailable: bool = True
    ) -> RestaurantDetail:
        r = await self.get_restaurant(restaurant_id)
        categories = await self.repos.get_menu_categories(r.menu_id)  # branches sell the main branch's menu
        items = [
            _for_customers(i)
            for i in await self.repos.list_items(r.menu_id)
            # Prescription-only medicines are never shown to customers (the partner's own menu lists them).
            if i.is_active and not i.requires_prescription and (include_unavailable or i.is_available)
        ]
        groups = await self.repos.list_option_groups(r.menu_id)
        by_cat: dict[str, list[MenuItem]] = {}
        for item in items:
            by_cat.setdefault(item.category_id, []).append(item)
        sections = [
            MenuSection(category=c, items=by_cat.get(c.id, [])) for c in categories if by_cat.get(c.id)
        ]
        used = {gid for i in items for gid in i.option_group_ids}
        return RestaurantDetail(
            restaurant=await self._card(r, location, datetime.now(UTC)),
            address=r.address,
            location=r.location,
            opening_hours=r.opening_hours,
            avg_prep_minutes=r.expected_prep_minutes,
            sections=sections,
            option_groups={gid: g for gid, g in groups.items() if gid in used},
            group_orders=r.vertical in GROUP_SHOPS
            and (await self.repos.get_growth_config()).group_orders_enabled,
        )

    async def search(
        self,
        query: str,
        *,
        location: GeoPoint | None = None,
        limit: int = 20,
        vertical: str | None = None,
        city: str | None = None,
    ) -> dict[str, Any]:
        tokens = query_tokens(query)
        if not tokens:
            raise ValidationFailed("Search query is too short")
        now = datetime.now(UTC)
        # An item names the menu it is on (`item.restaurant_id`), which for a business with branches is its main
        # branch's. The shop to show for it is one that sells that menu: the open branch nearest the customer
        # (the lists' choice, `one_branch_each`), which need not be the main branch.
        sellers: dict[str, list[Restaurant]] = {}
        for r in await self.open_to_customers():
            if (vertical is not None and r.vertical.value != vertical) or (
                city is not None and r.city != city
            ):
                continue
            if location is not None and haversine_km(r.location, location) > CITY_WIDE_KM:
                continue  # another city's shops, as in the lists
            sellers.setdefault(r.menu_id, []).append(r)

        def shop_for(menu_id: str) -> Restaurant:
            return min(
                sellers[menu_id],
                key=lambda r: (
                    not (is_open(r.opening_hours, now) and r.is_accepting_orders),
                    haversine_km(r.location, location) if location is not None else 0.0,
                    r.menu_restaurant_id is not None,
                    r.id,
                ),
            )

        items = await self.repos.items.find(
            where=[("search_keywords", "array_contains_any", tokens)], limit=400
        )
        q_tokens = set(words_of(query))
        scored: list[tuple[float, MenuItem]] = []
        for item in items:
            if item.restaurant_id not in sellers or not item.is_active or item.requires_prescription:
                continue
            hits = len(q_tokens & set(item.search_keywords))
            name_bonus = 2 if query.lower() in item.name.lower() else 0
            scored.append((hits + name_bonus + min(item.popularity, 500) / 500, item))
        scored.sort(key=lambda s: -s[0])
        restaurants = await self.list_restaurants(
            location=location, query=query, limit=10, vertical=vertical, city=city
        )
        found = [(score, item, shop_for(item.restaurant_id)) for score, item in scored[: max(limit, 60)]]

        def away(shop: Restaurant) -> float | None:
            return round(haversine_km(shop.location, location), 2) if location is not None else None

        # Goods from the nearest shops come first (owner, 2026-11-26): items in stock at open shops, then by the
        # shop's distance from the customer, then the best match. Without a location, the best match first.
        found.sort(
            key=lambda f: (
                not (f[1].is_available and is_open(f[2].opening_hours, now) and f[2].is_accepting_orders),
                away(f[2]) if location is not None else 0.0,
                -f[0],
            )
        )
        return {
            "items": [
                {
                    "item": item,
                    "restaurant_id": shop.id,
                    "restaurant_name": shop.name,
                    "vertical": shop.vertical.value,
                    "distance_km": away(shop),
                }
                for _, item, shop in found[:limit]
            ],
            "restaurants": restaurants,
        }

    async def renew_search_words(self) -> int:
        """After a change to how items are found (`WORDS_VERSION`): works out the words of every item again, once."""
        done = await self.repos.store.get(WORDS_DONE) or {}
        if done.get("version") == WORDS_VERSION:
            return 0
        shops = {r.id: r for r in await self.repos.restaurants.find()}
        changed = 0
        for item in await self.repos.items.find():
            shop = shops.get(item.restaurant_id)
            words = item_words(item, shop.cuisines if shop else [])
            if words != item.search_keywords:
                await self.repos.items.update(item.id, {"search_keywords": words})
                changed += 1
        await self.repos.store.set(WORDS_DONE, {"version": WORDS_VERSION})
        return changed

    async def browse_categories(self, vertical: str, *, city: str | None = None) -> list[dict[str, Any]]:
        """Categories for a service page, with how many merchants each one has (empty ones are hidden)."""
        if vertical not in CATEGORIES_BY_VERTICAL:
            raise ValidationFailed("This service has no categories", details={"vertical": vertical})
        merchants = [
            r
            for r in await self.open_to_customers()
            if r.vertical.value == vertical and (city is None or r.city == city)
        ]
        promotions = await self._active_promotions(datetime.now(UTC))
        out: list[dict[str, Any]] = []
        for cat in CATEGORIES_BY_VERTICAL[vertical]:
            if cat.id == PROMOTIONS:
                count = sum(1 for r in merchants if r.id in promotions)
            else:
                count = sum(1 for r in merchants if category_matches(cat, r.cuisines))
            if count:
                out.append({"id": cat.id, "name": cat.name, "emoji": cat.emoji, "merchants": count})
        return out

    async def services(self, *, city: str | None = None, interstate: bool = True) -> list[dict[str, Any]]:
        """What Yummy Chops offers: the home-screen bubbles and the assistant's knowledge of services.
        `interstate`: whether a route to another city can be booked yet."""
        merchants = [r for r in await self.open_to_customers() if city is None or r.city == city]
        counts = {v: sum(1 for r in merchants if r.vertical == v) for v in MERCHANT_VERTICALS}
        cfg = await self.repos.get_pricing_config()
        parcel_cities = sorted({z.city for z in cfg.zones if z.is_active})
        closed = set() if await self.switches.on(PHARMACIES) else {Vertical.PHARMACY}
        return [
            *(
                {
                    "id": vertical.value,
                    "name": name,
                    "tagline": tagline,
                    "available": counts[vertical] > 0,
                    "merchants": counts[vertical],
                    **({"coming_soon": [vertical.value]} if vertical in closed else {}),
                }
                for vertical, name, tagline in MERCHANT_SERVICES
            ),
            {
                "id": "parcel",
                "name": "Package Delivery",
                "tagline": "Send packages across the city by bike, now or later"
                + (", and interstate by waybill" if interstate else ""),
                "available": city is None or city in parcel_cities,
                "options": [
                    "instant",
                    "scheduled",
                    *(["interstate"] if interstate else []),
                ],
                "coming_soon": [] if interstate else ["interstate"],
                "cities": parcel_cities,
            },
        ]

    async def cuisines(self, vertical: str | None = None) -> list[dict[str, Any]]:
        counts: dict[str, int] = {}
        for r in await self.open_to_customers():
            if vertical is not None and r.vertical.value != vertical:
                continue
            for c in r.cuisines:
                counts[c] = counts.get(c, 0) + 1
        return [
            {"name": k, "restaurants": v} for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ]

    # ---------------------------------------------------------------- partner management -------
    async def on_record(self, principal: Principal, restaurant_id: str, what: str, **facts: Any) -> None:
        """Prices and opening hours are argued about later: who changed them and when, also when it was one of our own team.
        What is sold out for today is not kept here, it changes all day long."""
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action=f"restaurant.{what}",
            resource_type="restaurant",
            resource_id=restaurant_id,
            details=facts,
        )

    async def update_settings(
        self, principal: Principal, restaurant_id: str, data: RestaurantSettingsInput
    ) -> Restaurant:
        require_restaurant(principal, restaurant_id, "settings")
        r = await self.get_restaurant(restaurant_id, include_inactive=True)
        sent = data.model_dump(exclude_unset=True)
        # An empty value clears the phone number or a picture; for anything else it means "leave it as it is".
        changes = {k: v for k, v in sent.items() if v is not None or k in ("phone", "image_url", "cover_url")}
        if "is_accepting_orders" in changes:
            changes["paused_until"] = None  # closed here means until they open again
        updated = Restaurant.model_validate({**r.model_dump(), **changes})
        ways = changes.keys() & {"supports_delivery", "supports_pickup"}
        if ways and not (updated.supports_delivery or updated.supports_pickup):
            raise ValidationFailed(
                "Keep delivery or pickup on. To stop orders for a while, pause your shop.",
                details={"field": "supports_delivery"},
            )
        await self.repos.restaurants.save(updated)
        if facts := _changed(r, updated, changes.keys() - {"paused_until"}):
            await self.on_record(principal, restaurant_id, "settings_changed", **facts)
        return updated

    async def set_accepting_orders(
        self, principal: Principal, restaurant_id: str, accepting: bool, minutes: int | None = None
    ) -> Restaurant:
        """`minutes`: only a pause, which ends by itself."""
        require_restaurant(principal, restaurant_id, "orders")
        restaurant = await self.get_restaurant(restaurant_id, include_inactive=True)
        if accepting and restaurant.vertical == Vertical.PHARMACY and not await self.switches.on(PHARMACIES):
            raise ValidationFailed(
                "Pharmacies open for orders once Yummy Chops has its licence from the Pharmacy Council of Nigeria. "
                "You can already set up your products."
            )
        changes: dict[str, Any] = {"is_accepting_orders": accepting, "paused_until": None}
        if not accepting and minutes is not None:
            # Opening for the first time has its own conditions (below): a pause must not go around them.
            if not restaurant.is_accepting_orders and restaurant.paused_until is None:
                raise ValidationFailed(
                    "Your shop is not taking orders at the moment, so there is nothing to pause."
                )
            changes["paused_until"] = datetime.now(UTC) + timedelta(minutes=minutes)
        if accepting and restaurant.status == RestaurantStatus.PENDING:
            # A newly approved shop stays hidden from customers until it first opens for orders, and it can only do
            # that with something to sell (ops can also activate it from the Command Centre).
            if not any(item.is_available for item in await self.repos.list_items(restaurant.menu_id)):
                raise ValidationFailed(
                    "Add at least one available item to your menu before opening for orders"
                )
            # A suspended business cannot carry on through a branch that has not opened yet.
            if restaurant.business_id and await suspended_branch(self.repos, restaurant.business_id):
                raise PermissionDenied(
                    "A branch of this business is suspended, so this one cannot open for orders. "
                    "Please contact partner support."
                )
            changes["status"] = RestaurantStatus.ACTIVE.value
        await self.repos.restaurants.update(restaurant_id, changes)
        before = restaurant.is_accepting_orders, restaurant.paused_until
        if before != (accepting, changes["paused_until"]):
            paused = not accepting and minutes is not None
            what = "opened_for_orders" if accepting else "paused" if paused else "closed_for_orders"
            await self.on_record(principal, restaurant_id, what, **({"minutes": minutes} if paused else {}))
        return await self.get_restaurant(restaurant_id, include_inactive=True)

    async def set_categories(
        self, principal: Principal, restaurant_id: str, names: list[str]
    ) -> list[MenuCategory]:
        require_restaurant(principal, restaurant_id, "menu")
        if not 1 <= len(names) <= 40:
            raise ValidationFailed("Provide between 1 and 40 categories")
        menu = await self._menu_of(restaurant_id)
        before = await self.repos.get_menu_categories(menu)
        existing = {c.name.lower(): c for c in before}
        cats = [
            MenuCategory(
                id=existing[n.lower()].id if n.lower() in existing else uuid.uuid4().hex[:12],
                name=n,
                position=i,
            )
            for i, n in enumerate(names)
        ]
        await self.repos.set_menu_categories(menu, cats)
        if [c.name for c in before] != names:
            await self.on_record(principal, restaurant_id, "menu_categories_changed", categories=names)
        return cats

    async def _validate_item_refs(self, restaurant_id: str, data: ItemInput) -> None:
        cats = {c.id for c in await self.repos.get_menu_categories(restaurant_id)}
        if data.category_id not in cats:
            raise ValidationFailed("Unknown menu category", details={"category_id": data.category_id})
        if data.option_group_ids:
            groups = await self.repos.option_groups.get_many(data.option_group_ids)
            if any(
                groups.get(g) is None or groups[g].restaurant_id != restaurant_id
                for g in data.option_group_ids
            ):
                raise ValidationFailed("Unknown option group")

    async def create_item(self, principal: Principal, restaurant_id: str, data: ItemInput) -> MenuItem:
        require_restaurant(principal, restaurant_id, "menu")
        item = await self.add_item(restaurant_id, data)
        facts = {"item": item.name, "price_kobo": item.price_kobo}
        await self.on_record(principal, restaurant_id, "menu_item_added", **facts)
        return item

    async def add_item(self, restaurant_id: str, data: ItemInput) -> MenuItem:
        r = await self.get_restaurant(restaurant_id, include_inactive=True)
        await self._validate_item_refs(r.menu_id, data)
        item = MenuItem(
            id=uuid.uuid4().hex,
            restaurant_id=r.menu_id,
            business_id=r.business_id,  # every item a business lists carries its unique ID
            **data.model_dump(),
        )
        item.search_keywords = item_words(item, r.cuisines)
        await self.repos.items.create(item)
        return item

    async def _menu_of(self, restaurant_id: str) -> str:
        """Branches sell their main branch's menu: a menu change made from any branch changes that menu."""
        return (await self.get_restaurant(restaurant_id, include_inactive=True)).menu_id

    async def _owned_item(self, restaurant_id: str, item_id: str) -> MenuItem:
        item = await self.repos.items.get(item_id)
        if item is None or item.restaurant_id != await self._menu_of(restaurant_id) or not item.is_active:
            raise NotFound("Menu item not found")
        return item

    async def update_item(
        self, principal: Principal, restaurant_id: str, item_id: str, data: ItemInput
    ) -> MenuItem:
        require_restaurant(principal, restaurant_id, "menu")
        before, item = await self.change_item(restaurant_id, item_id, data)
        if facts := _changed(before, item, data.model_fields_set):
            prices = {"price_before_kobo": before.price_kobo, "price_kobo": item.price_kobo}
            facts |= prices if before.price_kobo != item.price_kobo else {}
            await self.on_record(principal, restaurant_id, "menu_item_changed", item=item.name, **facts)
        return item

    async def change_item(
        self, restaurant_id: str, item_id: str, data: ItemInput
    ) -> tuple[MenuItem, MenuItem]:
        """As it was, and as it is now."""
        r = await self.get_restaurant(restaurant_id, include_inactive=True)
        current = await self._owned_item(restaurant_id, item_id)
        await self._validate_item_refs(r.menu_id, data)
        # Only what the request sent changes: an edit that leaves out the photo, prep time or position keeps them.
        changes = data.model_dump(exclude_unset=True)
        if current.stock_left == 0 and changes.get("stock_left", 0) != 0:
            changes |= availability(True)  # there is more of it now
        changes["search_keywords"] = item_words(current.model_copy(update=changes), r.cuisines)
        item = MenuItem.model_validate({**current.model_dump(), **changes})
        # Not the whole item: an order that comes in meanwhile lowers what is left of it.
        await self.repos.items.update(item_id, {key: getattr(item, key) for key in changes})
        return current, item

    async def set_stock(
        self, principal: Principal, restaurant_id: str, item_id: str, left: int | None
    ) -> MenuItem:
        """How many the shop has now, or that it does not count them (None)."""
        require_restaurant(principal, restaurant_id, "menu", "menu_availability")
        item = await self._owned_item(restaurant_id, item_id)
        changes = {"stock_left": left, **availability(left != 0)}
        await self.repos.items.update(item_id, changes)
        return item.model_copy(update=changes)

    async def set_item_availability(
        self,
        principal: Principal,
        restaurant_id: str,
        item_id: str,
        available: bool,
        until: SoldOutFor = "changed",
    ) -> MenuItem:
        require_restaurant(principal, restaurant_id, "menu", "menu_availability")
        item = await self._owned_item(restaurant_id, item_id)
        changes = availability(available, until)
        if available and item.stock_left == 0:
            changes["stock_left"] = None  # there is more of it, and nobody said how many
        await self.repos.items.update(item_id, changes)
        return item.model_copy(update=changes)

    async def set_choice_availability(
        self,
        principal: Principal,
        restaurant_id: str,
        group_id: str,
        choice_id: str,
        available: bool,
        until: SoldOutFor = "changed",
    ) -> OptionGroup:
        """One choice of an option group ("no more chicken"), by whoever works in the kitchen."""
        require_restaurant(principal, restaurant_id, "menu", "menu_availability")
        menu = await self._menu_of(restaurant_id)

        async def fn(tx: Transaction) -> OptionGroup:
            path = self.repos.option_groups.path(group_id)
            doc = await tx.get(path)
            if doc is None or doc.get("restaurant_id") != menu:
                raise NotFound("Option group not found")
            group = OptionGroup.model_validate(doc)
            if all(choice.id != choice_id for choice in group.choices):
                raise NotFound("Choice not found")
            group.choices = [
                choice.model_copy(update=availability(available, until)) if choice.id == choice_id else choice
                for choice in group.choices
            ]
            tx.set(path, to_doc(group))
            return group

        return await self.repos.store.run_transaction(fn)

    async def delete_item(self, principal: Principal, restaurant_id: str, item_id: str) -> None:
        require_restaurant(principal, restaurant_id, "menu")
        item = await self._owned_item(restaurant_id, item_id)
        await self.repos.items.update(item_id, {"is_active": False, "is_available": False})
        facts = {"item": item.name, "price_kobo": item.price_kobo}
        await self.on_record(principal, restaurant_id, "menu_item_removed", **facts)

    async def upsert_option_group(
        self, principal: Principal, restaurant_id: str, data: OptionGroupInput, group_id: str | None = None
    ) -> OptionGroup:
        require_restaurant(principal, restaurant_id, "menu")
        menu = await self._menu_of(restaurant_id)
        existing = await self.repos.option_groups.get(group_id) if group_id else None
        if group_id and (existing is None or existing.restaurant_id != menu):
            raise NotFound("Option group not found")
        group = OptionGroup(id=group_id or uuid.uuid4().hex, restaurant_id=menu, **data.model_dump())
        await self.repos.option_groups.save(group)
        if existing is None:
            now = group.model_dump(mode="json", exclude={"id", "restaurant_id"})
            await self.on_record(
                principal, restaurant_id, "menu_choices_added", choices_of=group.name, now=now
            )
        elif facts := _changed(existing, group, data.model_dump()):
            await self.on_record(
                principal, restaurant_id, "menu_choices_changed", choices_of=group.name, **facts
            )
        return group

    async def menu_for_partner(self, principal: Principal, restaurant_id: str) -> dict[str, Any]:
        require_restaurant(principal, restaurant_id, "orders")
        r = await self.get_restaurant(restaurant_id, include_inactive=True)
        return {
            "restaurant": own_shop(r),
            "categories": await self.repos.get_menu_categories(r.menu_id),
            "items": [i for i in await self.repos.list_items(r.menu_id) if i.is_active],
            "option_groups": list((await self.repos.list_option_groups(r.menu_id)).values()),
        }


def own_shop(r: Restaurant) -> dict[str, Any]:
    """A shop as the people who work there read it: also whether it is open now by its hours. (A pause is something else.)"""
    return {**r.model_dump(), **opening(r.opening_hours, datetime.now(UTC))}


FEW = 10
WORDS_DONE = "platform_configuration/search_words"


def _changed(before: BaseModel, after: BaseModel, fields: Iterable[str]) -> dict[str, Any]:
    """For the record: which of these are different now, what they were and what they are. Empty when nothing is."""
    old, new = before.model_dump(mode="json"), after.model_dump(mode="json")
    names = sorted(name for name in fields if old.get(name) != new.get(name))
    if not names:
        return {}
    return {
        "changed": [name.removesuffix("_kobo") for name in names],
        "before": {name: old.get(name) for name in names},
        "now": {name: new.get(name) for name in names},
    }


def item_words(item: MenuItem, cuisines: list[str]) -> list[str]:
    return search_keywords(item.name, item.description, " ".join(item.tags), " ".join(cuisines))


def _for_customers(item: MenuItem) -> MenuItem:
    """Customers read "only 3 left"; how much a shop has in store is its own business."""
    if item.stock_left is None or item.stock_left <= FEW:
        return item
    return item.model_copy(update={"stock_left": None})


def one_branch_each(
    cards: list[RestaurantCard], branch_of: dict[str, tuple[str, bool]]
) -> list[RestaurantCard]:
    """Businesses with branches show once: the branch that is open and nearest to the customer (the one their order
    goes to); without a location, the main branch."""
    best: dict[str, RestaurantCard] = {}

    def rank(c: RestaurantCard) -> tuple[Any, ...]:
        return (
            not (c.is_open and c.is_accepting_orders),
            c.distance_km is None,
            c.distance_km or 0,
            not branch_of[c.id][1],
        )

    out: list[RestaurantCard] = []
    for card in cards:
        if card.id not in branch_of:
            out.append(card)
            continue
        business = branch_of[card.id][0]
        if business not in best or rank(card) < rank(best[business]):
            best[business] = card
    return out + list(best.values())


async def suspended_branch(repos: Repositories, business_id: str) -> bool:
    """Whether any shop of the business is suspended. While one is, the business cannot add a branch or open one
    that has not opened yet (services/business.py)."""
    shops = await repos.restaurants.find(where=[("business_id", "==", business_id)], limit=100)
    return any(shop.status == RestaurantStatus.SUSPENDED for shop in shops)


def restaurant_geohash(r: Restaurant) -> Restaurant:
    return r.model_copy(update={"geohash": geohash_encode(r.location.lat, r.location.lng, 9)})


def _voucher_live(v: Voucher, now: datetime) -> bool:
    if not v.is_active:
        return False
    if v.starts_at and now < v.starts_at:
        return False
    if v.ends_at and now >= v.ends_at:
        return False
    return v.usage_limit is None or v.used_count < v.usage_limit
