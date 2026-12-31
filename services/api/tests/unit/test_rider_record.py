"""How a rider did (ADR-0043): which jobs count for what, and that a slow shop is not the rider's fault."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from gudmeal_api.domain.models import AssignmentStatus as Status
from gudmeal_api.domain.models import DeliveryAssignment, Order
from gudmeal_api.domain.rider_record import figures, was_on_time

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
SPARE = timedelta(minutes=15)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def ride(km: float) -> int:
    return round(km * 3)


def job(number: int = 1, status: Status = Status.COMPLETED, taken: float | None = 0, **more):
    return DeliveryAssignment.model_construct(
        **{
            "id": f"j{number}",
            "order_id": f"o{number}",
            "status": status,
            "offered_at": at(number / 100),
            "accepted_at": None if taken is None else at(taken),
            "responded_at": None,
            "distance_to_restaurant_km": 2,  # six minutes
            "unseen": False,
            "ended_by": None,
            "decline_reason": None,
            "reason_code": None,
            "trip_order_ids": [],
            **more,
        }
    )


def order(number: int = 1, *, ready: float = 10, picked_up: float = 12, delivered: float | None = 32, **more):
    """The rider was at the shop after 7 minutes, waited 5, and rode 20. Promised for 12:40."""
    return Order.model_construct(
        **{
            "id": f"o{number}",
            "trip_id": None,
            "ready_at": at(ready),
            "rider_assigned_at": at(0),
            "arrived_at_shop_at": at(7),
            "picked_up_at": at(picked_up),
            "delivered_at": None if delivered is None else at(delivered),
            "promised_delivery_at": at(40),
            "travel_minutes": 20,
            **more,
        }
    )


def test_what_became_of_the_jobs():
    found = figures(
        [
            job(1),
            job(2, Status.ACCEPTED, 5),
            job(3, Status.DECLINED, None, reason_code="too_far", decline_reason="Too far away: Epe"),
            job(4, Status.DECLINED, None, reason_code="too_far"),
            job(5, Status.EXPIRED, None),
            job(6, Status.EXPIRED, None, unseen=True),  # their app was closed: they never saw it
            job(7, Status.CANCELLED, 1, ended_by="rider", decline_reason="Flat tyre"),
            job(8, Status.CANCELLED, 1, ended_by="watch"),
            job(9, Status.CANCELLED, 1, ended_by="staff"),  # our doing
            job(10, Status.CANCELLED, None),  # somebody else was quicker
        ],
        [],
        SPARE,
        ride,
    )
    counted = {k: found[k] for k in ("offers", "accepted", "declined", "missed", "handed_back", "taken_away")}
    assert counted == {
        "offers": 8,
        "accepted": 5,
        "declined": 2,
        "missed": 1,
        "handed_back": 1,
        "taken_away": 1,
    }
    assert found["acceptance_rate"] == round(5 / 8, 3)
    assert found["reasons"] == [{"text": "Too far away", "count": 2}, {"text": "Flat tyre", "count": 1}]
    assert (found["delivered"], found["on_time_rate"], found["to_shop_minutes"]) == (0, None, None)


def test_a_trip_is_one_job_however_many_shops_it_has():
    given_back = {
        "status": Status.CANCELLED,
        "trip_id": "t",
        "ended_by": "rider",
        "reason_code": "bike_problem",
    }
    found = figures([job(1, **given_back), job(2, **given_back), job(3)], [], SPARE, ride)
    assert (found["offers"], found["accepted"], found["handed_back"]) == (2, 2, 1)
    assert found["reasons"] == [{"text": "A problem with the bike", "count": 1}]


def test_how_long_the_way_was_is_not_always_known():
    """Chosen by the team while their app was closed. In time is in time; for the rest nobody can tell whose fault it was."""
    somewhere = job(1, distance_to_restaurant_km=None)
    assert was_on_time([order(delivered=50)], somewhere, SPARE, ride) is True
    assert was_on_time([order(delivered=90)], somewhere, SPARE, ride) is None


def test_the_times_of_a_delivery():
    found = figures([job(1)], [order(1), order(2, delivered=None)], SPARE, ride)
    assert (found["delivered"], found["on_time_rate"]) == (1, 1)
    assert (found["to_shop_minutes"], found["wait_at_shop_minutes"]) == (7, 5)


@pytest.mark.parametrize(
    ("this_order", "on_time"),
    [
        (order(delivered=54), True),  # 14 minutes after the promise: still within what we allow
        (order(delivered=56), False),
        # The food was ready only at 12:50. At the door at 1:20, long after the promise, but as fast as they could.
        (order(ready=50, picked_up=52, delivered=80), True),
        (order(ready=50, picked_up=52, delivered=90), False),  # and this one took a detour
        (order(ready_at=None), None),
        (order(delivered=None), None),
    ],
)
def test_a_late_shop_is_not_the_riders_fault(this_order, on_time):
    assert was_on_time([this_order], job(1), SPARE, ride) is on_time


def test_a_rider_who_was_called_late_has_the_time_from_then():
    """Nobody was found for 40 minutes; the one who then took it was quick."""
    late = order(ready=10, picked_up=50, delivered=70)
    assert was_on_time([late], job(1, taken=40), SPARE, ride) is True
    assert was_on_time([late], job(1, taken=0), SPARE, ride) is False


def test_a_trip_is_one_delivery_with_one_job():
    one, two = order(1, trip_id="t"), order(2, trip_id="t", ready=30, picked_up=33, delivered=60)
    covers_both = job(1, trip_order_ids=["o1", "o2"])
    found = figures([covers_both], [one, two], SPARE, ride)
    assert (found["delivered"], found["on_time_rate"]) == (2, 1)  # had to wait for the second shop
    assert was_on_time([one, order(2, trip_id="t", delivered=90)], covers_both, SPARE, ride) is False


def test_jobs_from_before_the_moment_was_kept():
    old = job(1, Status.COMPLETED, None, responded_at=at(1))
    assert figures([old], [order(1)], SPARE, ride)["accepted"] == 1
    asked_only = job(2, Status.DECLINED, None, responded_at=at(1))
    assert figures([asked_only], [], SPARE, ride)["accepted"] == 0
