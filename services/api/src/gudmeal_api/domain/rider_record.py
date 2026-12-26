"""How a rider did lately (docs/adr/0043-shop-and-rider-records.md): the jobs they took, gave back and brought, and how long
the steps took.

A shop that is slow is not the rider's fault: whether they were on time is measured from when the food was ready and they
could be there, and the time they wait at shops is shown by itself."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from .models import AssignmentStatus, DeliveryAssignment, Order
from .reliability import median_minutes, share
from .rider_reasons import REASONS
from .times import HAND_OVER, NEXT_SHOP, handed_over_from

Ride = Callable[[float], int]  # minutes for a distance in kilometres


def taken_at(job: DeliveryAssignment) -> datetime | None:
    """Since when the job was theirs; None when they were only asked."""
    if job.accepted_at is not None:
        return job.accepted_at
    # From before the moment was kept by itself.
    done = job.status in (AssignmentStatus.ACCEPTED, AssignmentStatus.COMPLETED)
    return job.responded_at if done else None


def how_many(jobs: Iterable[DeliveryAssignment]) -> int:
    """All orders of a trip are one job."""
    return len({job.trip_id or job.id for job in jobs})


def was_on_time(
    trip: Sequence[Order], job: DeliveryAssignment | None, spare: timedelta, ride: Ride
) -> bool | None:
    """Whether everything of a trip was at the door by the promised time or, where that was not in the rider's hands, as
    soon as they could have brought it. None when a time is missing, or how far they had to the shop."""
    delivered = [o.delivered_at for o in trip if o.delivered_at is not None]
    ready = [at for o in trip if (at := handed_over_from(o)) is not None]
    if len(delivered) < len(trip) or len(ready) < len(trip):
        return None
    taken = (taken_at(job) if job else None) or min(
        (o.rider_assigned_at for o in trip if o.rider_assigned_at is not None), default=None
    )
    if taken is None:
        return None
    promised = [o.promised_delivery_at for o in trip if o.promised_delivery_at is not None]
    if promised and max(delivered) <= max(promised) + spare:
        return True
    if job is not None and job.distance_to_restaurant_km is None:
        return None
    at_shop = taken + timedelta(minutes=ride(job.distance_to_restaurant_km or 0) if job else 0)
    due = (
        max(at_shop, *ready)
        + HAND_OVER * len(trip)
        + NEXT_SHOP * (len(trip) - 1)
        + timedelta(minutes=max(o.travel_minutes or 0 for o in trip))
    )
    return max(delivered) <= due + spare


def figures(
    jobs: Iterable[DeliveryAssignment], orders: Iterable[Order], spare: timedelta, ride: Ride
) -> dict[str, Any]:
    """`jobs`: what this rider was offered or given; `orders`: what they delivered."""
    jobs, orders = list(jobs), list(orders)
    taken = [j for j in jobs if taken_at(j) is not None]
    declined = [j for j in jobs if j.status == AssignmentStatus.DECLINED]
    # An offer that ran out while their app was closed says nothing about them.
    missed = [j for j in jobs if j.status == AssignmentStatus.EXPIRED and not j.unseen]
    given_back = [j for j in taken if j.ended_by == "rider"]
    taken_away = [j for j in taken if j.ended_by == "watch"]
    by_order = _latest_job(taken)
    trips: dict[str, list[Order]] = {}
    for order in orders:
        if order.delivered_at is not None:
            trips.setdefault(order.trip_id or order.id, []).append(order)
    timely = [
        found
        for trip in trips.values()
        if (found := was_on_time(trip, by_order.get(trip[0].id), spare, ride)) is not None
    ]
    said = {
        (j.trip_id or j.id, _reason(j)) for j in [*declined, *given_back] if j.decline_reason or j.reason_code
    }
    reasons = Counter(reason for _, reason in sorted(said))
    offers = how_many(taken) + len(declined) + len(missed)
    return {
        "offers": offers,
        "accepted": how_many(taken),
        "declined": len(declined),
        "missed": len(missed),
        "handed_back": how_many(given_back),
        "taken_away": how_many(taken_away),  # they did not come to the shop, and another rider was called
        "delivered": sum(len(trip) for trip in trips.values()),
        "acceptance_rate": share(how_many(taken), offers),
        "on_time_rate": share(sum(timely), len(timely)),
        "to_shop_minutes": median_minutes(
            (taken_at(by_order[o.id]), o.arrived_at_shop_at) for o in orders if o.id in by_order
        ),
        "wait_at_shop_minutes": median_minutes((o.arrived_at_shop_at, o.picked_up_at) for o in orders),
        "reasons": [{"text": text, "count": n} for text, n in reasons.most_common(5)],
    }


def _latest_job(jobs: Iterable[DeliveryAssignment]) -> Mapping[str, DeliveryAssignment]:
    """The job behind each order: one job can cover a whole trip, and an order can come to the same rider twice."""
    found: dict[str, DeliveryAssignment] = {}
    for job in sorted(jobs, key=lambda j: j.offered_at):
        for order_id in job.trip_order_ids or [job.order_id]:
            found[order_id] = job
    return found


def _reason(job: DeliveryAssignment) -> str:
    return REASONS.get(job.reason_code or "") or " ".join((job.decline_reason or "").split())[:120]
