"""How reliable a shop is (ADR-0043): what counts against it, what does not, and the score."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from gudmeal_api.domain.hours import availability, tomorrow_morning
from gudmeal_api.domain.models import NotCounted, Order, OrderChange, Restaurant
from gudmeal_api.domain.operations import ReliabilityRules, ReliabilityWeights
from gudmeal_api.domain.reliability import acceptance_rate, against, figures, score, was_late
from gudmeal_api.services.engagement import with_stars

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
RULES = ReliabilityRules()


def order(number: int = 1, **changes) -> Order:
    """An order that the shop took after two minutes, had ready in time, and that reached the customer."""
    return Order.model_construct(
        **{
            "id": f"o{number}",
            "vertical": "food",
            "leg_of": None,
            "submitted_at": T0,
            "accepted_at": T0 + timedelta(minutes=2),
            "prep_minutes": 20,
            "prep_promised_minutes": 20,
            "ready_at": T0 + timedelta(minutes=20),
            "completed_at": T0 + timedelta(minutes=60),
            "cancelled_by": None,
            "cancellation_reason": None,
            "not_counted": None,
            "changes": [],
            **changes,
        }
    )


NOT_TAKEN = {"accepted_at": None, "ready_at": None, "completed_at": None}
REJECTED = {**NOT_TAKEN, "cancelled_by": "restaurant", "cancellation_reason": "Sold  out"}
UNANSWERED = {**NOT_TAKEN, "cancelled_by": "system", "cancellation_reason": "restaurant_timeout"}
CALLED_OFF = {
    "ready_at": None,
    "completed_at": None,
    "cancelled_by": "restaurant",
    "cancellation_reason": "No light",
}
LATE = {"ready_at": T0 + timedelta(minutes=28)}
SOLD_OUT = OrderChange(
    id="c1", line=0, item_id="z", name="Zobo", quantity=1, state="removed", asked_at=T0, asked_by="kitchen"
)


@pytest.mark.parametrize(
    ("what_happened", "counts"),
    [
        ({}, []),
        (REJECTED, ["rejected"]),
        (UNANSWERED, ["unanswered"]),
        (CALLED_OFF, ["called_off"]),
        (LATE, ["late"]),
        ({"ready_at": T0 + timedelta(minutes=26)}, []),  # five minutes over the promise are fine
        # Asked for more time: late all the same, measured by what was promised first.
        ({**LATE, "prep_minutes": 40}, ["late"]),
        # Others called it off.
        ({**NOT_TAKEN, "cancelled_by": "customer", "cancellation_reason": "Changed my mind"}, []),
        (
            {**CALLED_OFF, "cancelled_by": "staff", "cancellation_reason": "No rider"},
            [],
        ),
        # The customer did, because the shop had not got what they wanted (ADR-0046).
        ({**CALLED_OFF, "cancelled_by": "customer", "cancellation_reason": "item_sold_out"}, ["called_off"]),
    ],
)
def test_what_counts_against_a_shop(what_happened, counts):
    assert against(order(**what_happened), RULES, wrong=()) == counts


def test_the_figures_of_a_shop():
    orders = [
        *(order(n) for n in range(1, 5)),
        order(5, changes=[SOLD_OUT]),
        order(
            6, changes=[SOLD_OUT.model_copy(update={"state": "withdrawn", "answered_by": "shop"})]
        ),  # found
        order(7, **LATE),
        order(8, **REJECTED),
        order(9, **{**REJECTED, "cancellation_reason": "Sold out"}),
        order(10, **UNANSWERED),
        order(11, **CALLED_OFF),
        order(12, **{**NOT_TAKEN, "cancelled_by": "customer"}),
    ]
    found = figures(orders, RULES, wrong={"o1"})
    assert found["orders"] == {
        "received": 12,
        "accepted": 8,
        "rejected": 2,
        "unanswered": 1,
        "called_off": 1,
        "cancelled_by_customers": 1,
        "sold_out": 1,
        "late": 1,
        "completed": 7,
        "wrong": 1,
        "not_counted": 0,
    }
    assert found["acceptance_rate"] == round(8 / 11, 3) == acceptance_rate(orders)
    assert found["keeping_rate"] == round(7 / 8, 3)
    assert found["late_rate"] == round(1 / 7, 3) and found["correct_rate"] == round(6 / 7, 3)
    assert (found["accept_minutes"], found["prep_minutes"]) == (2, 18)
    assert found["reasons"] == [{"text": "Sold out", "count": 2}, {"text": "No light", "count": 1}]


def test_an_order_the_team_left_out_counts_for_nothing():
    mark = NotCounted(reason="The power was off in the whole street", by="ops", at=T0)
    found = figures([order(1), order(2, **REJECTED, not_counted=mark)], RULES)
    assert found["acceptance_rate"] == 1 and found["orders"]["not_counted"] == 1
    assert found["reasons"] == []


def test_packages_and_orders_that_never_reached_the_shop_say_nothing_about_it():
    never_paid = {**NOT_TAKEN, "submitted_at": None, "cancelled_by": "system"}
    found = figures([order(1, **never_paid), order(2, vertical="parcel")], RULES)
    assert found["orders"]["received"] == 0
    assert found["acceptance_rate"] is None and found["late_rate"] is None and found["prep_minutes"] is None


def test_a_perfect_shop_has_100_and_a_new_one_has_no_score():
    good = [order(n) for n in range(10)]
    assert score(figures(good, RULES), 5, 3, RULES)["score"] == 100
    new = score(figures(good[:9], RULES), 5, 3, RULES)
    assert (new["score"], new["orders"]) == (None, 9)  # nine orders are too few to say


def test_the_score_is_the_weighted_parts():
    orders = [order(n) for n in range(8)] + [order(8, **REJECTED), order(9, **UNANSWERED)]
    found = score(figures(orders, RULES), 4.0, 12, RULES)
    assert found["parts"] == {
        "accepting": 0.8,
        "keeping": 1,
        "on_time": 1,
        "correct": 1,
        "rating": 0.75,
    }
    assert found["score"] == round(0.8 * 30 + 20 + 20 + 20 + 0.75 * 10)  # 92


def test_the_weight_of_a_part_without_data_goes_to_the_others():
    turned_down = [order(n, **REJECTED) for n in range(10)]
    found = score(figures(turned_down, RULES), 0, 0, RULES)
    assert found["parts"] == {
        "accepting": 0,
        "keeping": None,
        "on_time": None,
        "correct": None,
        "rating": None,
    }
    assert found["score"] == 0
    # Nobody rated it yet: that alone does not lower a score.
    assert score(figures([order(n) for n in range(10)], RULES), 0, 0, RULES)["score"] == 100


def test_the_weights_are_the_teams():
    only_time = ReliabilityRules(
        weights=ReliabilityWeights(accepting=0, keeping=0, on_time=1, correct=0, rating=0)
    )
    orders = [order(n) for n in range(5)] + [order(n, **LATE) for n in range(5, 10)]
    assert score(figures(orders, only_time), 1, 50, only_time)["score"] == 50
    with pytest.raises(ValidationError):
        ReliabilityWeights(accepting=0, keeping=0, on_time=0, correct=0, rating=0)


def test_late_is_measured_from_the_first_promise_or_else_the_only_one():
    assert not was_late(order(ready_at=None), timedelta())
    old = order(prep_promised_minutes=None, prep_minutes=10)  # before first promises were kept
    assert was_late(old, timedelta(minutes=5)) and not was_late(old, timedelta(minutes=10))


def test_one_more_rating_always_counts():
    shop = {"rating": 4.7, "rating_count": 100}  # from before the sum was kept
    for _ in range(100):
        shop |= with_stars(shop, 5)
    assert shop == {"rating": 4.85, "rating_count": 200, "rating_sum": 970}
    assert with_stars({}, 3) == {"rating": 3, "rating_count": 1, "rating_sum": 3}
    # A version that knows nothing of the sum was back for a while and counted five more.
    kept = {"rating": 5.0, "rating_count": 15, "rating_sum": 50}
    assert with_stars(kept, 5) == {"rating": 5.0, "rating_count": 16, "rating_sum": 80}


# --- a pause, and what has run out, end by themselves
def shop_closed(until: datetime | None) -> Restaurant:
    return Restaurant(
        id="s",
        name="Shop",
        slug="shop",
        location={"lat": 6.4, "lng": 3.4},
        address="1 Street",
        is_accepting_orders=False,
        paused_until=until,
    )


def test_a_pause_that_is_over_is_over():
    now = datetime.now(UTC)
    assert not shop_closed(None).is_accepting_orders  # closed until they open it
    assert not shop_closed(now + timedelta(minutes=5)).is_accepting_orders
    ended = shop_closed(now - timedelta(seconds=1))
    assert ended.is_accepting_orders and ended.paused_until is None


@pytest.mark.parametrize(
    ("now", "back"),
    [
        (datetime(2026, 12, 25, 13, 0, tzinfo=UTC), datetime(2026, 12, 26, 4, 0, tzinfo=UTC)),
        # Half past one at night, in a shop that is still open: later that same morning.
        (datetime(2026, 12, 26, 0, 30, tzinfo=UTC), datetime(2026, 12, 26, 4, 0, tzinfo=UTC)),
    ],
)
def test_sold_out_for_today_ends_at_five_in_the_morning(now, back):
    assert tomorrow_morning(now) == back


def test_saying_that_something_ran_out_forgets_an_old_end():
    assert availability(False) == {"is_available": False, "sold_out_until": None}
    assert availability(True, "today") == {"is_available": True, "sold_out_until": None}
    assert availability(False, "today")["sold_out_until"] > datetime.now(UTC)
