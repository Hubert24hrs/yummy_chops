"""Unauthenticated discovery endpoints (SEO pages and browsing before sign-in)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Response
from pydantic import Field
from sqlalchemy import text

from ...domain import places
from ...domain.cities import CITIES
from ...domain.geo import GeoPoint
from ...domain.notices import Way
from ...domain.pricing import fees_in_words
from ...errors import NotFound, ServiceUnavailable, ValidationFailed
from ...services.catalog import RestaurantCard, RestaurantDetail, Sort
from ..deps import Ctr

router = APIRouter(prefix="/v1", tags=["public"])

#: Services sold by merchants (Package Delivery is a courier job, not a shop).
MerchantVertical = Literal["food", "beauty", "grocery", "pharmacy", "market"]
PriceLevel = Annotated[int, Field(ge=1, le=4)]


def _location(lat: float | None, lng: float | None) -> GeoPoint | None:
    if (lat is None) != (lng is None):
        raise ValidationFailed("Provide both lat and lng")
    return GeoPoint(lat=lat, lng=lng) if lat is not None and lng is not None else None


@router.get("/media/{path:path}")
async def media(path: str, c: Ctr) -> Response:
    """Shops' public pictures (menu photos), kept by the API (services/menu_tools.py)."""
    data, content_type = await c.menu_tools.media(path)
    return Response(
        content=data,
        media_type=content_type,
        # Every photo has its own name, so it can be kept for a year.
        headers={"Cache-Control": "public, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/health")
async def health() -> dict[str, str]:
    # `service` lets a test app tell this API from anything else that answers on the same Wi-Fi
    # (mobile/core/lib/src/test_server.dart looks for exactly this name).
    return {"status": "ok", "service": "gudmeal-api"}


@router.get("/ready")
async def ready(c: Ctr) -> dict[str, str]:
    try:
        async with c.db.session() as s:
            await s.execute(text("SELECT 1"))
    except Exception as exc:
        raise ServiceUnavailable("Database unavailable") from exc
    return {"status": "ready"}


@router.get("/restaurants", response_model=list[RestaurantCard])
async def list_restaurants(
    c: Ctr,
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
    cuisine: Annotated[str | None, Query(max_length=40)] = None,
    q: Annotated[str | None, Query(max_length=60)] = None,
    open_now: bool = False,
    sort: Sort = "recommended",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    vertical: Literal["food", "beauty", "grocery", "pharmacy", "market", "all"] = "food",
    city: Annotated[str | None, Query(max_length=30)] = None,
    category: Annotated[str | None, Query(max_length=30)] = None,
    pickup: bool = False,
    min_rating: Annotated[float | None, Query(ge=1, le=5)] = None,
    price_level: Annotated[list[PriceLevel] | None, Query(max_length=4)] = None,
    max_km: Annotated[float | None, Query(gt=0, le=60)] = None,
    max_minutes: Annotated[int | None, Query(ge=5, le=240)] = None,
    ids: Annotated[str | None, Query(max_length=6000)] = None,
) -> list[RestaurantCard]:
    """Merchants for a service: restaurants (`vertical=food`, default), beauty shops, supermarkets
    (`grocery`), pharmacies or market shoppers (`market`). `price_level` can be given several times; `max_km` and
    `max_minutes` count with a location; `ids` (with commas between them) are somebody's favourites."""
    return await c.catalog.list_restaurants(
        location=_location(lat, lng),
        cuisine=cuisine,
        query=q,
        open_now=open_now,
        sort=sort,
        limit=limit,
        vertical=None if vertical == "all" else vertical,
        city=city,
        category=category,
        pickup_only=pickup,
        min_rating=min_rating,
        price_levels=price_level or (),
        max_km=max_km,
        max_minutes=max_minutes,
        ids=None if ids is None else {i for i in ids.split(",")[:100] if i},
    )


@router.get("/restaurants/{restaurant_id}", response_model=RestaurantDetail)
async def restaurant_detail(
    restaurant_id: str,
    c: Ctr,
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
) -> RestaurantDetail:
    return await c.catalog.get_restaurant_detail(restaurant_id, location=_location(lat, lng))


@router.get("/restaurants/{restaurant_id}/reviews")
async def restaurant_reviews(
    restaurant_id: str, c: Ctr, limit: Annotated[int, Query(ge=1, le=50)] = 20
) -> list[Any]:
    return await c.reviews.for_restaurant(restaurant_id, limit)


@router.get("/search")
async def search(
    c: Ctr,
    q: Annotated[str, Query(min_length=2, max_length=60)],
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
    vertical: MerchantVertical | None = None,
    city: Annotated[str | None, Query(max_length=30)] = None,
) -> dict[str, Any]:
    return await c.catalog.search(q, location=_location(lat, lng), vertical=vertical, city=city)


@router.get("/cuisines")
async def cuisines(c: Ctr, vertical: MerchantVertical | None = None) -> list[dict[str, Any]]:
    return await c.catalog.cuisines(vertical)


@router.get("/services")
async def services(c: Ctr, city: Annotated[str | None, Query(max_length=30)] = None) -> list[dict[str, Any]]:
    """Yummy Chops' services (Order Food, Pharmacy, Beauty & Skin Care, Shop & Groceries, Buy Foodstuff, Package
    Delivery) and their availability."""
    return await c.catalog.services(city=city, interstate=await c.waybills.bookable())


@router.get("/services/{vertical}/categories")
async def service_categories(
    vertical: MerchantVertical, c: Ctr, city: Annotated[str | None, Query(max_length=30)] = None
) -> list[dict[str, Any]]:
    return await c.catalog.browse_categories(vertical, city=city)


@router.get("/places/areas")
async def place_areas(city: Annotated[str | None, Query(max_length=30)] = None) -> list[dict[str, Any]]:
    """Neighbourhoods we serve (approximate centres) for address entry without a map pin."""
    return [{"name": a.name, "city": a.city, "lat": a.lat, "lng": a.lng} for a in places.areas(city)]


@router.get("/places/resolve")
async def place_resolve(
    q: Annotated[str, Query(min_length=2, max_length=200)],
    city: Annotated[str | None, Query(max_length=30)] = None,
) -> dict[str, Any]:
    """Best-matching neighbourhood for free text, e.g. '12 Admiralty Way, Lekki Phase 1'."""
    area = places.find_area(q, city)
    if area is None:
        raise NotFound("We couldn't place that address. Add the neighbourhood, e.g. 'Yaba' or 'GRA Enugu'.")
    return {"name": area.name, "city": area.city, "lat": area.lat, "lng": area.lng}


@router.get("/cities")
async def cities() -> list[dict[str, Any]]:
    return [
        {"id": x.id, "name": x.name, "state": x.state, "center": x.center.model_dump()}
        for x in CITIES.values()
    ]


@router.get("/config/public")
async def public_config(c: Ctr) -> dict[str, Any]:
    cfg = await c.repos.get_pricing_config()
    switches = {key: s["enabled"] for key, s in (await c.switches.all()).items()}
    support = c.settings.support_contacts()
    return {
        "currency": "NGN",
        "service_fee_bps": cfg.service_fee_bps,
        "service_fee_min_kobo": cfg.service_fee_min_kobo,
        "service_fee_max_kobo": cfg.service_fee_max_kobo,
        "small_order_threshold_kobo": cfg.small_order_threshold_kobo,
        "small_order_fee_kobo": cfg.small_order_fee_kobo,
        "vat_bps": cfg.vat_bps,
        "zones": [
            {"id": z.id, "name": z.name, "center": z.center, "radius_km": z.radius_km}
            for z in cfg.zones
            if z.is_active
        ],
        "features": switches,
        "payment_providers": sorted(c.providers),
        "fees_text": fees_in_words(cfg),
        # True on a server filled with the invented demo shops (never staging or production): the website keeps them
        # out of search engines, and a Google Play build for customers refuses such a server.
        "demo_shops": c.settings.seed_demo_data,
        # Interstate waybills: false while every route runs through sample hubs or carriers (online until real
        # logistics partners are saved), so the website and the apps show them as coming soon.
        "waybills": {"bookable": await c.waybills.bookable()},
        "plus": {
            "enabled": cfg.plus.enabled,
            "price_kobo": cfg.plus.price_kobo,
            "period_days": cfg.plus.period_days,
            "free_delivery_min_subtotal_kobo": cfg.plus.free_delivery_min_subtotal_kobo,
            "service_fee_discount_bps": cfg.plus.service_fee_discount_bps,
            "points_multiplier": cfg.plus.points_multiplier,
        },
        "cities": [{"id": x.id, "name": x.name} for x in CITIES.values()],
        # The other ways to get news (the profile's `notices`): only the ones that are set up can be chosen.
        "notices": {way.value: way in c.notifier.channels.ways for way in (Way.EMAIL, Way.SMS, Way.WHATSAPP)},
        # An empty contact is not set up yet: the apps show it as "coming soon". `placeholders` is true while any
        # contact is missing; app builds from before 2026-11-21 read only that flag and grey out all three.
        "support": {
            "whatsapp": support.get("whatsapp", ""),
            "phone": support.get("phone", ""),
            "email": support.get("email", ""),
            "hours": c.settings.support_hours,
            "placeholders": len(support) < 3,
        },
    }
