"""Rider eligibility and scoring for dispatch. Pure functions — the service layer handles offers/timeouts."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from .geo import GeoPoint, haversine_km
from .models import (
    AssignmentStatus,
    DeliveryAssignment,
    Order,
    RiderProfile,
    RiderStatus,
    VehicleType,
)
from .order_state import OrderStatus
from .rider_record import taken_at
from .times import FIRST_WAITS, can_be_collected


@dataclass(frozen=True)
class DispatchConfig:
    max_pickup_radius_km: float = 6.0
    max_active_deliveries: int = 2
    #: A second delivery is collected and brought this close to the first one (`go_together`).
    together_pickup_km: float = 1.0
    together_door_km: float = 2.0
    max_location_age_seconds: int = 180
    vehicle_max_delivery_km: dict[VehicleType, float] = field(
        default_factory=lambda: {
            VehicleType.BICYCLE: 3.0,
            # Every shop delivers anywhere in its city (2026-11-26): motorcycles and cars cover the whole city.
            VehicleType.MOTORCYCLE: 60.0,
            VehicleType.CAR: 60.0,
        }
    )
    # Score weights (lower total score = better candidate).
    w_distance: float = 1.0  # per km to the restaurant
    w_load: float = 1.5  # per active delivery
    w_acceptance: float = 2.0  # (1 - acceptance rate)
    w_rating: float = 0.8  # (5 - rating)
    avg_pickup_speed_kmh: float = 20.0


@dataclass(frozen=True)
class RankedRider:
    rider_id: str
    score: float
    distance_to_restaurant_km: float
    eta_to_restaurant_minutes: int


@dataclass(frozen=True)
class Way:
    """One delivery: from where to where, when it can be collected, and whether it is on the rider's bike already."""

    pickup: GeoPoint
    door: GeoPoint
    ready: datetime
    on_the_bike: bool = False


def way_of(order: Order, now: datetime) -> Way:
    return Way(
        pickup=order.restaurant_location,
        door=order.delivery_address.location if order.delivery_address else order.restaurant_location,
        ready=max(can_be_collected(order, now), now),
        on_the_bike=order.status in (OrderStatus.PICKED_UP, OrderStatus.IN_TRANSIT),
    )


def go_together(in_hand: Sequence[Way], new: Sequence[Way], cfg: DispatchConfig) -> bool:
    """What a rider with a delivery in hand may take as well: something from next door that is ready at about the same
    time and goes to the same corner of the city, and only as long as nothing is on the bike. With anything else
    somebody would wait for food that is getting cold while its rider goes elsewhere."""
    return not any(a.on_the_bike for a in in_hand) and all(
        haversine_km(a.pickup, b.pickup) <= cfg.together_pickup_km
        and haversine_km(a.door, b.door) <= cfg.together_door_km
        and abs(a.ready - b.ready) <= FIRST_WAITS
        for a in in_hand
        for b in new
    )


def turned_down(job: DeliveryAssignment) -> bool:
    """The rider said no, or had it and did not bring it: they are not asked for it again. An offer that ran out, or was
    taken back before they answered, says nothing about them."""
    return job.status == AssignmentStatus.DECLINED or taken_at(job) is not None


def left_the_trip(job: DeliveryAssignment) -> bool:
    """They had a part of this trip, and gave all of it back or did not come for it: the rest is for somebody else too. Not
    so when only one shop was closed, or one order was called off."""
    if job.status != AssignmentStatus.CANCELLED or taken_at(job) is None:
        return False
    by_choice = job.ended_by == "rider" and job.reason_code not in (None, "shop_closed")
    return by_choice or job.ended_by in ("staff", "watch")


def ineligibility_reasons(
    rider: RiderProfile,
    *,
    restaurant_location: GeoPoint,
    delivery_distance_km: float,
    now: datetime,
    cfg: DispatchConfig,
    in_hand: Sequence[Way] = (),
    new: Sequence[Way] = (),
) -> list[str]:
    """Everything that speaks against this rider for the job; empty when they can take it. `in_hand`: the deliveries
    they are on; `new`: those they would get."""
    away = haversine_km(rider.last_location, restaurant_location) if rider.last_location else 0.0
    seen = rider.last_location_at if rider.last_location is not None else None
    against = {
        "not_active": rider.status != RiderStatus.ACTIVE,
        "offline": not rider.is_online,
        "no_location": seen is None,
        "stale_location": seen is not None and (now - seen).total_seconds() > cfg.max_location_age_seconds,
        "at_capacity": len(rider.active_order_ids) >= cfg.max_active_deliveries,
        "other_way": not go_together(in_hand, new, cfg),
        "vehicle_unsuitable": delivery_distance_km > cfg.vehicle_max_delivery_km.get(rider.vehicle, 0),
        "too_far": away > cfg.max_pickup_radius_km,
    }
    return [reason for reason, applies in against.items() if applies]


#: The same for the team, who may still choose this rider.
IN_WORDS = {
    "not_active": "Their account is not active",
    "offline": "They are offline",
    "no_location": "We do not know where they are",
    "stale_location": "We have not heard from their phone for some minutes",
    "at_capacity": "They are on other deliveries already",
    "other_way": "They have a delivery that goes another way, or is on their bike already",
    "vehicle_unsuitable": "The way is too long for their vehicle",
    "too_far": "They are far from the pickup",
}


def score_rider(rider: RiderProfile, restaurant_location: GeoPoint, cfg: DispatchConfig) -> float:
    assert rider.last_location is not None
    distance = haversine_km(rider.last_location, restaurant_location)
    return round(
        cfg.w_distance * distance
        + cfg.w_load * len(rider.active_order_ids)
        + cfg.w_acceptance * (1 - rider.acceptance_rate)
        + cfg.w_rating * (5 - rider.rating),
        4,
    )


def acceptance_rate(accepted: int, received: int) -> float:
    """The share of the offers made to a rider that they took; 1 while there were none, as for a new rider. Never above
    1, whatever was counted: their record allows no more, and one that cannot be read would stop the search for riders
    for every order."""
    return min(1.0, round(accepted / received, 3)) if received > 0 else 1.0


def rank_riders(
    riders: list[RiderProfile],
    *,
    restaurant_location: GeoPoint,
    delivery_distance_km: float,
    now: datetime,
    cfg: DispatchConfig | None = None,
    exclude: set[str] | None = None,
    in_hand: Mapping[str, Sequence[Way]] | None = None,
    new: Sequence[Way] = (),
) -> list[RankedRider]:
    cfg = cfg or DispatchConfig()
    exclude = exclude or set()
    in_hand = in_hand or {}
    ranked: list[RankedRider] = []
    for rider in riders:
        if rider.uid in exclude:
            continue
        if ineligibility_reasons(
            rider,
            restaurant_location=restaurant_location,
            delivery_distance_km=delivery_distance_km,
            now=now,
            cfg=cfg,
            in_hand=in_hand.get(rider.uid, ()),
            new=new,
        ):
            continue
        assert rider.last_location is not None
        distance = haversine_km(rider.last_location, restaurant_location)
        ranked.append(
            RankedRider(
                rider_id=rider.uid,
                score=score_rider(rider, restaurant_location, cfg),
                distance_to_restaurant_km=round(distance, 2),
                eta_to_restaurant_minutes=max(1, round(distance / cfg.avg_pickup_speed_kmh * 60)),
            )
        )
    ranked.sort(key=lambda r: (r.score, r.rider_id))
    return ranked
