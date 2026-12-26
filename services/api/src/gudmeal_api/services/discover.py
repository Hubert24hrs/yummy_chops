"""Discover feed: dish-first sections for the Discover tab of the apps.

Three sections for everybody, each a short list of hero dishes for the dish carousel:

* ``most_loved``   - the most ordered dishes in the city (one per kitchen, ranked by popularity);
* ``new_kitchens`` - signature dishes from kitchens that joined recently;
* ``top_rated``    - the signature dish of each of the best-rated kitchens.

And one for a signed-in customer, ``for_you``: what they order again, their favourite kitchens, the kinds of food they
named (not once they switched personalisation off).

Prices are shown exactly as the menu lists them; delivery fee / ETA come from the catalog card, so the
numbers match the rest of the app. Each dish also carries an ``art`` key (``rice``, ``soup_swallow``,
``skewers``...) that the apps use to draw an illustrated plate until the kitchen uploads a photo.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from ..domain.allergens import found_in, suits
from ..domain.cities import CITIES
from ..domain.geo import GeoPoint
from ..domain.models import CustomerProfile, ItemKind, MenuItem, Order, Restaurant, RestaurantStatus, Vertical
from ..domain.order_state import OrderStatus
from ..errors import ValidationFailed
from ..repositories import Repositories
from .catalog import CatalogService, RestaurantCard

SectionId = Literal["most_loved", "new_kitchens", "top_rated", "for_you"]

#: Kitchens that joined within this many days count as "new".
NEW_KITCHEN_DAYS = 120
#: Kitchens need at least this many ratings before they can be called "top rated".
TOP_RATED_MIN_RATINGS = 50
#: How many of a customer's latest orders say what they like.
ORDERS_LOOKED_AT = 60
#: Dish kinds that can headline the carousel (no drinks, add-ons or retail products).
HERO_KINDS = {ItemKind.MAIN, ItemKind.COMBO, ItemKind.SNACK, ItemKind.DESSERT, ItemKind.SIDE}

# Ordered: the first family whose keyword appears in the dish name (or tags) wins.
_ART_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("pizza", ("pizza",)),
    ("wrap", ("shawarma", "wrap", "burrito")),
    ("broth", ("pepper soup", "peppersoup", "point and kill")),
    ("skewers", ("suya", "kilishi", "skewer", "kebab", "asun")),
    ("bowl", ("salad", "bowl", "parfait", "yoghurt", "yogurt", "granola", "abacha")),
    (
        "soup_swallow",
        (
            "egusi",
            "efo",
            "gbegiri",
            "ewedu",
            "amala",
            "eba",
            "semo",
            "fufu",
            "pounded yam",
            "edikang",
            "afang",
            "okra",
            "ogbono",
            "onugbu",
            "oha",
            "banga",
            "owerri",
            "swallow",
            "soup",
        ),
    ),
    ("rice", ("jollof", "fried rice", "ofada", "rice", "quinoa", "coconut rice")),
    (
        "bites",
        ("puff", "chops", "meat pie", "samosa", "spring roll", "fries", "chips", "moi moi", "akara", "pie"),
    ),
    (
        "grill",
        (
            "grill",
            "chicken",
            "croaker",
            "fish",
            "turkey",
            "goat",
            "gizzard",
            "bbq",
            "barbecue",
            "bole",
            "wings",
        ),
    ),
)


def plate_art(item: MenuItem) -> str:
    """The illustrated-plate family for a dish: a presentation hint, never used for pricing."""
    text = " ".join([item.name, *item.tags]).lower()
    for family, keywords in _ART_RULES:
        if any(k in text for k in keywords):
            return family
    return "plate"


class DiscoverDish(BaseModel):
    item_id: str
    restaurant_id: str
    restaurant_name: str
    area: str
    city: str
    name: str
    description: str
    price_kobo: int
    image_url: str | None
    art: str
    kind: str
    tags: list[str]
    dietary: list[str]
    allergens: list[str]
    spice_level: int
    serves: int
    prep_minutes: int | None
    likes: int = Field(description="How many times the dish was ordered (popularity)")
    rating: float = Field(description="The kitchen's rating out of 5")
    rating_count: int
    eyebrow: str
    has_options: bool
    is_available: bool
    is_open: bool
    is_accepting_orders: bool
    is_new_kitchen: bool
    distance_km: float | None = None
    eta_minutes: int | None = None
    delivery_fee_kobo: int | None = None
    delivers_to_location: bool | None = None


class DiscoverSection(BaseModel):
    id: SectionId
    title: str
    subtitle: str
    dishes: list[DiscoverDish]


class DiscoverFeed(BaseModel):
    city: str | None
    generated_at: datetime
    sections: list[DiscoverSection]


def _signature_dishes(items: list[MenuItem], count: int) -> list[MenuItem]:
    """A kitchen's best dishes to headline with: active hero kinds, most ordered first."""
    heroes = [i for i in items if i.is_active and i.kind in HERO_KINDS]
    # Dishes you can order now first; sides only headline when a kitchen has no mains, combos or snacks.
    heroes.sort(
        key=lambda i: (not i.is_available, i.kind == ItemKind.SIDE, -i.popularity, i.position, i.name)
    )
    return heroes[:count]


class DiscoverService:
    def __init__(self, repos: Repositories, catalog: CatalogService) -> None:
        self.repos = repos
        self.catalog = catalog

    async def dishes(
        self,
        *,
        city: str | None = None,
        location: GeoPoint | None = None,
        limit: int = 6,
        now: datetime | None = None,
    ) -> DiscoverFeed:
        if city is not None and city not in CITIES:
            raise ValidationFailed("We don't operate in that city yet", details={"city": city})
        now = now or datetime.now(UTC)
        limit = max(1, min(limit, 12))

        # Cards carry open-now, delivery fee and ETA for the customer's location (same maths as the lists).
        cards = {
            c.id: c
            for c in await self.catalog.list_restaurants(
                location=location, city=city, vertical=Vertical.FOOD.value, limit=100
            )
        }
        kitchens: dict[str, Restaurant] = {
            r.id: r
            for r in await self.repos.restaurants.find(
                where=[("status", "==", RestaurantStatus.ACTIVE.value)]
            )
            if r.id in cards
        }
        menus = {rid: await self.repos.list_items(r.menu_id) for rid, r in kitchens.items()}
        new_since = now - timedelta(days=NEW_KITCHEN_DAYS)

        def is_new(r: Restaurant) -> bool:
            return r.created_at is not None and r.created_at >= new_since

        def dish(r: Restaurant, item: MenuItem, eyebrow: str) -> DiscoverDish:
            # `r` is the kitchen the customer orders from. `item.restaurant_id` is the menu the dish is on, which
            # for a branch is the main branch's: it is not the shop to show.
            return _to_dish(item, r, cards[r.id], eyebrow=eyebrow, is_new_kitchen=is_new(r))

        sections: list[DiscoverSection] = []

        # Most loved: the single most ordered dish of each kitchen, ranked across the city.
        signature = [(r, d) for r in kitchens.values() for d in _signature_dishes(menus[r.id], 1)]
        signature.sort(key=lambda s: (-s[1].popularity, s[1].name))
        loved = [
            dish(r, item, f"#{rank} Most loved dish")
            for rank, (r, item) in enumerate(signature[:limit], start=1)
        ]
        if loved:
            sections.append(
                DiscoverSection(
                    id="most_loved",
                    title="Most loved dishes",
                    subtitle="What everyone near you is ordering",
                    dishes=loved,
                )
            )

        # New kitchens: newest first, up to two dishes each so a single newcomer still fills the carousel.
        newcomers = sorted(
            (r for r in kitchens.values() if is_new(r)),
            key=lambda r: (r.created_at or now, r.rating),
            reverse=True,
        )
        fresh: list[DiscoverDish] = []
        per_kitchen = 1 if len(newcomers) >= 3 else 2
        for r in newcomers:
            for item in _signature_dishes(menus[r.id], per_kitchen):
                fresh.append(dish(r, item, f"New kitchen · {r.area}" if r.area else "New kitchen"))
        if fresh:
            sections.append(
                DiscoverSection(
                    id="new_kitchens",
                    title="New kitchen discoveries",
                    subtitle=f"Fresh from kitchens that joined in the last {NEW_KITCHEN_DAYS // 30} months",
                    dishes=fresh[:limit],
                )
            )

        # Top rated: each well-reviewed kitchen's signature dish, best kitchens first.
        rated = sorted(
            (r for r in kitchens.values() if r.rating_count >= TOP_RATED_MIN_RATINGS),
            key=lambda r: (-r.rating, -r.rating_count, r.name),
        )
        top: list[DiscoverDish] = []
        for r in rated:
            best = _signature_dishes(menus[r.id], 1)
            if best:
                top.append(dish(r, best[0], f"Top-rated kitchen · {r.rating:.1f}★"))
        if top:
            sections.append(
                DiscoverSection(
                    id="top_rated",
                    title="From top-rated kitchens",
                    subtitle="Signature dishes from the best-reviewed kitchens",
                    dishes=top[:limit],
                )
            )
        return DiscoverFeed(city=city, generated_at=now, sections=sections)

    async def for_you(
        self,
        uid: str,
        *,
        city: str | None = None,
        location: GeoPoint | None = None,
        limit: int = 6,
        now: datetime | None = None,
    ) -> DiscoverSection:
        """Dishes this customer may want now. None once they switched it off, and never one they must not eat."""
        if city is not None and city not in CITIES:
            raise ValidationFailed("We don't operate in that city yet", details={"city": city})
        section = DiscoverSection(
            id="for_you", title="For you", subtitle="From what you order and like", dishes=[]
        )
        profile = await self.repos.customers.get(uid) or CustomerProfile(uid=uid)
        if not profile.personalisation_consent:
            return section
        past = await self.repos.orders.find(
            where=[("customer_id", "==", uid)], order_by=[("created_at", "desc")], limit=ORDERS_LOOKED_AT
        )
        enjoyed = [o for o in past if o.vertical == Vertical.FOOD and o.status in ENJOYED]
        cards = {
            c.id: c
            for c in await self.catalog.list_restaurants(
                location=location, city=city, vertical=Vertical.FOOD.value, limit=100
            )
            if c.is_accepting_orders
        }
        now = now or datetime.now(UTC)
        kitchens = await self.repos.restaurants.get_many(list(cards))
        per_kitchen: Counter[str] = Counter()
        seen: set[str] = set()
        async for kitchen_id, item, why in self._ideas(profile, enjoyed, kitchens):
            if len(section.dishes) >= max(1, min(limit, 12)):
                break
            if item.id in seen or per_kitchen[kitchen_id] >= 2 or not _fits(profile, item):
                continue
            seen.add(item.id)
            per_kitchen[kitchen_id] += 1
            r = kitchens[kitchen_id]
            is_new = r.created_at is not None and r.created_at >= now - timedelta(days=NEW_KITCHEN_DAYS)
            section.dishes.append(_to_dish(item, r, cards[kitchen_id], eyebrow=why, is_new_kitchen=is_new))
        return section

    async def _ideas(
        self, profile: CustomerProfile, enjoyed: list[Order], kitchens: dict[str, Restaurant]
    ) -> AsyncIterator[tuple[str, MenuItem, str]]:
        """(kitchen, dish, why), the best first: what they had before, then their favourites, then their kinds of food."""
        times = Counter(
            (o.restaurant_id, item_id)
            for o in enjoyed
            if o.restaurant_id in kitchens
            for item_id in dict.fromkeys(line.item_id for line in o.lines)
        )
        had = times.most_common(30)  # as often as another one: the later one first
        items = await self.repos.items.get_many([item_id for (_, item_id), _ in had])
        for (kitchen_id, item_id), n in had:
            if (item := items.get(item_id)) is not None:
                yield kitchen_id, item, f"You ordered this {n} times" if n > 1 else "You had this before"
        for kitchen_id in profile.favourite_restaurant_ids:
            if kitchen_id in kitchens:
                for item in _signature_dishes(await self.repos.list_items(kitchens[kitchen_id].menu_id), 1):
                    yield kitchen_id, item, "From your favourites"
        for cuisine in profile.favourite_cuisines:
            likely = [r for r in kitchens.values() if cuisine.lower() in (c.lower() for c in r.cuisines)]
            for r in sorted(likely, key=lambda r: (-r.rating, -r.rating_count, r.name))[:3]:
                for item in _signature_dishes(await self.repos.list_items(r.menu_id), 1):
                    yield r.id, item, f"Because you like {cuisine.title()}"


#: An order that went well: one that was refunded or disputed says nothing about what they like.
ENJOYED = frozenset({OrderStatus.DELIVERED, OrderStatus.COMPLETED})


def _fits(profile: CustomerProfile, item: MenuItem) -> bool:
    if not (item.is_active and item.is_available) or item.kind not in HERO_KINDS:
        return False
    return not found_in(profile.allergens, item) and (not profile.dietary or suits(profile.dietary, item))


def _to_dish(
    item: MenuItem, r: Restaurant, card: RestaurantCard, *, eyebrow: str, is_new_kitchen: bool
) -> DiscoverDish:
    return DiscoverDish(
        item_id=item.id,
        restaurant_id=r.id,
        restaurant_name=r.name,
        area=r.area,
        city=r.city,
        name=item.name,
        description=item.description,
        price_kobo=item.price_kobo,
        image_url=item.image_url,
        art=plate_art(item),
        kind=item.kind.value,
        tags=item.tags,
        dietary=item.dietary,
        allergens=item.allergens,
        spice_level=item.spice_level,
        serves=item.serves,
        prep_minutes=item.prep_minutes or r.expected_prep_minutes,
        likes=item.popularity,
        rating=r.rating,
        rating_count=r.rating_count,
        eyebrow=eyebrow,
        has_options=bool(item.option_group_ids),
        is_available=item.is_available,
        is_open=card.is_open,
        is_accepting_orders=card.is_accepting_orders,
        is_new_kitchen=is_new_kitchen,
        distance_km=card.distance_km,
        eta_minutes=card.eta_minutes,
        delivery_fee_kobo=card.delivery_fee_kobo,
        delivers_to_location=card.delivers_to_location,
    )
