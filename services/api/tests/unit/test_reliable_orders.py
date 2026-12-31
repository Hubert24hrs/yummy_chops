"""The rules of ADR-0040: when a rider is called, when an order arrives, what counts as a problem, and who may still do
what with an order."""

from datetime import UTC, datetime, timedelta
from typing import get_args

import pytest

from gudmeal_api.domain import order_rules, wording
from gudmeal_api.domain.models import (
    DeliveryAddress,
    Fulfillment,
    GeoPoint,
    Order,
    OrderEvent,
    ParcelDetails,
    ParcelStop,
    PriceBreakdown,
    SettlementTerms,
    Vertical,
)
from gudmeal_api.domain.operations import OperationsConfig, with_defaults
from gudmeal_api.domain.order_state import ActorType, OrderStatus, can_transition
from gudmeal_api.domain.rider_reasons import ReportKind, in_words, words_for
from gudmeal_api.domain.times import (
    arrives_with_rider,
    arrives_without_rider,
    call_rider_at,
    can_be_collected,
    is_late,
    not_before_wished,
    ready_by,
)
from gudmeal_api.domain.watch import Rule, again_after, order_findings, priority_after

S, A = OrderStatus, ActorType
NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)  # 1:00 PM in Lagos
CFG = OperationsConfig().filled(accept_seconds=480, call_lead_minutes=15)
HERE = GeoPoint(lat=6.44, lng=3.46)


def ago(minutes: float) -> datetime:
    return NOW - timedelta(minutes=minutes)


def ahead(minutes: float) -> datetime:
    return NOW + timedelta(minutes=minutes)


def order(status: OrderStatus = S.PREPARING, **fields) -> Order:
    return Order(
        **{
            "id": "o1",
            "short_code": "ABC123",
            "customer_id": "c1",
            "restaurant_id": "r1",
            "restaurant_name": "Jollof Junction",
            "restaurant_location": HERE,
            "status": status,
            "fulfillment": Fulfillment.DELIVERY,
            "lines": [],
            "breakdown": PriceBreakdown(subtotal_kobo=0, total_kobo=0),
            "settlement": SettlementTerms(
                commission_bps=0, commission_kobo=0, rider_pay_kobo=0, restaurant_earning_kobo=0
            ),
            "delivery_address": DeliveryAddress(label="Home", line1="5 Admiralty Way", location=HERE),
            "quote_id": "q1",
            "created_at": ago(60),
            "updated_at": ago(1),
        }
        | fields
    )


def parcel(status: OrderStatus, **fields) -> Order:
    stop = ParcelStop(name="Ada", phone="+2348011111111", line1="5 Admiralty Way", location=HERE)
    return order(
        status,
        vertical=Vertical.PARCEL,
        parcel=ParcelDetails(
            pickup=stop, dropoff=stop, size="small", category="documents", description="Papers", city="lagos"
        ),
        **fields,
    )


def rules(o: Order, **kw) -> set[str]:
    return {f.rule for f in order_findings(o, CFG, NOW, **kw)}


# ---- when it is ready and when a rider is called -----------------------------------------------------------------


def test_a_shop_gives_a_time_and_is_late_after_it():
    o = order(accepted_at=ago(10), prep_minutes=20)
    assert ready_by(o) == ahead(10)
    assert not is_late(o, NOW)
    assert is_late(order(accepted_at=ago(30), prep_minutes=20), NOW)
    assert not is_late(order(accepted_at=ago(30), prep_minutes=20, ready_at=ago(5)), NOW)
    assert ready_by(parcel(S.READY_FOR_PICKUP, accepted_at=ago(10), prep_minutes=20)) is None


def test_an_overdue_order_is_not_expected_in_the_past():
    late = order(accepted_at=ago(30), prep_minutes=20)
    assert can_be_collected(late, NOW) == ahead(5)
    assert can_be_collected(order(S.READY_FOR_PICKUP, ready_at=ago(2)), NOW) == ago(2)


def test_a_rider_is_called_a_quarter_of_an_hour_before_the_food_is_ready():
    assert call_rider_at([order(accepted_at=NOW, prep_minutes=40)], 15, NOW) == ahead(25)
    assert call_rider_at([order(accepted_at=NOW, prep_minutes=10)], 15, NOW) <= NOW
    assert call_rider_at([order(accepted_at=NOW, prep_minutes=40)], 999, NOW) <= NOW
    assert call_rider_at([parcel(S.READY_FOR_PICKUP, ready_at=NOW)], 15, NOW) <= NOW


def test_the_rider_of_a_trip_comes_for_the_slowest_shop_but_nothing_gets_cold():
    quick, slow = (
        order(accepted_at=NOW, prep_minutes=20),
        order(accepted_at=NOW, prep_minutes=35, id="o2"),
    )
    # For the slow one, 15 minutes before it is ready and 5 more because there are two shops.
    assert call_rider_at([quick, slow], 15, NOW) == ahead(15)
    very_slow = order(accepted_at=NOW, prep_minutes=90, id="o3")
    # The quick one has been ready for ten minutes: go now, whatever the slow shop still needs.
    assert call_rider_at([quick, very_slow], 15, NOW) == ahead(30)


# ---- when it arrives ---------------------------------------------------------------------------------------------


def test_the_expected_arrival_counts_the_kitchen_the_wait_for_a_rider_and_the_ride():
    o = order(accepted_at=NOW, prep_minutes=20, travel_minutes=12)
    assert arrives_without_rider([o], NOW, buffer_minutes=8) == ahead(20 + 8 + 12)
    # Ready long ago and still nobody there: from now on, not from then.
    waiting = order(S.READY_FOR_PICKUP, ready_at=ago(30), travel_minutes=12)
    assert arrives_without_rider([waiting], NOW, buffer_minutes=8) == ahead(8 + 12)


def test_a_rider_who_is_early_waits_for_the_kitchen():
    assert arrives_with_rider(NOW, [(4, ahead(15))], 12) == ahead(15 + 3 + 12)
    assert arrives_with_rider(NOW, [(10, ago(5))], 12) == ahead(10 + 3 + 12)
    assert arrives_with_rider(NOW, [(10, ago(5)), (6, ahead(5))], 12) == ahead(10 + 3 + 6 + 3 + 12)
    assert arrives_with_rider(NOW, [], 12) == ahead(12)


def test_an_order_for_later_is_not_brought_before_its_time():
    assert not_before_wished([order(scheduled_for=ahead(60))], ahead(20)) == ahead(60)
    assert not_before_wished([order(scheduled_for=ahead(10))], ahead(20)) == ahead(20)
    # The time a package is collected at is not the time it arrives.
    assert not_before_wished([parcel(S.PAID, scheduled_for=ahead(60))], ahead(20)) == ahead(20)


# ---- what counts as a problem ------------------------------------------------------------------------------------


def test_the_team_hears_of_a_shop_that_does_not_answer_before_the_order_is_lost():
    assert rules(order(S.SUBMITTED_TO_RESTAURANT, submitted_at=ago(3))) == set()
    assert rules(order(S.SUBMITTED_TO_RESTAURANT, submitted_at=ago(4))) == {"not_accepted"}


def test_the_team_hears_of_food_that_is_not_ready():
    assert rules(order(accepted_at=ago(29), prep_minutes=20)) == set()
    assert rules(order(accepted_at=ago(30), prep_minutes=20)) == {"prep_late"}
    assert rules(order(accepted_at=ago(30), prep_minutes=20, ready_at=ago(8))) == set()


def test_the_team_hears_when_nobody_takes_an_order():
    waiting = {"ready_at": ago(20), "search_since": ago(10)}
    assert rules(order(S.READY_FOR_PICKUP, **waiting)) == {"no_rider"}
    assert rules(order(S.READY_FOR_PICKUP, **waiting | {"search_since": ago(9)})) == set()
    assert rules(order(S.READY_FOR_PICKUP, **waiting, fulfillment=Fulfillment.PICKUP)) == set()
    assert rules(order(S.READY_FOR_PICKUP, ready_at=ago(20))) == set()  # nobody was looked for yet


def test_the_team_hears_of_a_rider_who_does_not_come_or_goes_silent():
    taken = {"rider_id": "x", "rider_name": "Tunde", "rider_assigned_at": ago(25), "ready_at": ago(20)}
    assert rules(order(S.RIDER_ASSIGNED, **taken), seen_at=ago(1)) == {"rider_not_at_shop"}
    assert rules(order(S.RIDER_ASSIGNED, **taken, arrived_at_shop_at=ago(5)), seen_at=ago(1)) == set()
    assert rules(order(S.IN_TRANSIT, **taken), seen_at=ago(10)) == {"rider_silent"}
    # A rider who just took a job is not silent because their phone slept before.
    fresh = taken | {"rider_assigned_at": ago(2)}
    assert rules(order(S.RIDER_ASSIGNED, **fresh), seen_at=ago(60)) == set()


def test_a_rider_has_time_to_ride_there_and_no_reason_to_be_early():
    taken = {"rider_id": "x", "rider_name": "Tunde", "accepted_at": ago(60)}
    came_late = taken | {"rider_assigned_at": ago(24), "ready_at": ago(40)}
    assert rules(order(S.RIDER_ASSIGNED, **came_late), seen_at=NOW) == set()
    assert rules(order(S.RIDER_ASSIGNED, **came_late | {"rider_assigned_at": ago(25)}), seen_at=NOW) == {
        "rider_not_at_shop"
    }
    # They took it an hour ago. It is ready at 12:10, so they leave at 11:55 and are there by 12:20.
    early = taken | {"rider_assigned_at": ago(60)}
    assert rules(order(S.RIDER_ASSIGNED, **early, prep_minutes=70), seen_at=NOW) == set()
    assert "rider_not_at_shop" in rules(order(S.RIDER_ASSIGNED, **early, prep_minutes=50), seen_at=NOW)
    assert rules(order(S.RIDER_ASSIGNED, **early, prep_minutes=50, ready_at=ago(9)), seen_at=NOW) == set()


def test_the_team_reads_what_waits_for_a_rider():
    """Only operations can choose a rider, and a package comes from no shop ("from Package from Ada")."""

    def text(o: Order) -> str:
        return next(f.text for f in order_findings(o, CFG, NOW) if f.rule == "no_rider")

    waits = {"search_since": ago(60), "ready_at": ago(50), "accepted_at": ago(70), "prep_minutes": 10}
    says = "yet. Operations can choose a rider on the order page."
    assert text(order(S.READY_FOR_PICKUP, **waits)) == (
        f"Nobody has taken order ABC123 from Jollof Junction {says}"
    )
    package = parcel(S.READY_FOR_PICKUP, restaurant_name="Package from Ada", **waits)
    assert text(package) == f"Nobody has taken package ABC123 {says}"
    leg = order(S.READY_FOR_PICKUP, restaurant_name="Waybill YCW7K2M9Q (to the hub)", leg_of="w1", **waits)
    assert text(leg) == f"Nobody has taken the rider job ABC123 of Waybill YCW7K2M9Q (to the hub) {says}"


def test_the_team_hears_of_an_order_that_nobody_collects():
    ready = {"fulfillment": Fulfillment.PICKUP, "ready_at": ago(60)}
    [found] = order_findings(order(S.READY_FOR_PICKUP, **ready), CFG, NOW)
    assert (found.rule, found.priority) == ("not_collected", "normal")
    assert rules(order(S.READY_FOR_PICKUP, **ready | {"ready_at": ago(59)})) == set()
    # Ready early for one who said when they come.
    assert rules(order(S.READY_FOR_PICKUP, **ready, scheduled_for=ago(30))) == set()


def test_the_team_hears_of_a_delivery_past_its_time():
    assert rules(order(S.IN_TRANSIT, promised_delivery_at=ago(14))) == set()
    assert rules(order(S.IN_TRANSIT, promised_delivery_at=ago(15))) == {"delivery_late"}
    assert (
        rules(
            order(S.READY_FOR_PICKUP, fulfillment=Fulfillment.PICKUP, promised_delivery_at=ago(60)),
        )
        == set()
    )


def test_what_somebody_took_or_solved_is_not_forgotten():
    """After how long an alert whose reason is still there stands out again: every kind has a time."""
    soon = {r for r in get_args(Rule) if again_after(r) == timedelta(minutes=30)}
    assert soon == {
        "not_accepted",
        "prep_late",
        "no_rider",
        "rider_not_at_shop",
        "stuck",
        "rider_silent",
        "delivery_late",
        "rider_report",
        "rider_suspended",
    }
    assert {again_after(r) for r in ("under_review", "requests_waiting")} == {timedelta(hours=4)}
    assert max(again_after(r) for r in get_args(Rule)) == timedelta(days=1)


def test_an_alert_gets_more_urgent_the_longer_nobody_acts():
    assert priority_after(timedelta(minutes=9)) == "normal"
    assert priority_after(timedelta(minutes=10)) == "high"
    assert priority_after(timedelta(minutes=20)) == "urgent"


def test_limits_left_open_follow_the_servers_own_settings():
    saved = OperationsConfig.model_validate({"version": 3, "shops": {"accept_seconds": 300}})
    used = saved.filled(accept_seconds=480, call_lead_minutes=999)
    assert (used.shops.accept_seconds, used.riders.call_lead_minutes) == (300, 999)
    shown = with_defaults(saved, used)
    assert shown["riders"]["call_lead_minutes"] is None
    assert shown["defaults"]["riders"]["call_lead_minutes"] == 999 and shown["version"] == 3


# ---- who may still do what ---------------------------------------------------------------------------------------


def test_until_when_a_customer_may_cancel():
    may = lambda o: order_rules.customer_may_cancel(o, NOW)  # noqa: E731
    assert may(order(S.SUBMITTED_TO_RESTAURANT)) and may(order(S.PAID)) and may(order(S.DRAFT))
    assert not may(order(S.PREPARING))
    assert may(order(S.PREPARING, cancel_until=ahead(1))) and not may(order(S.PREPARING, cancel_until=ago(1)))
    # The food is ready: the minutes to think again are over.
    assert not may(order(S.READY_FOR_PICKUP, cancel_until=ahead(1)))
    offered = {"cancel_offered_at": ago(2)}
    assert may(order(S.READY_FOR_PICKUP, **offered)) and may(order(S.PREPARING, **offered))
    assert not may(order(S.RIDER_ASSIGNED, rider_id="x", **offered))
    assert not may(order(S.IN_TRANSIT, **offered))
    assert may(parcel(S.READY_FOR_PICKUP)) and not may(parcel(S.RIDER_ASSIGNED, rider_id="x"))


def test_everything_a_customer_may_do_is_also_a_legal_step():
    for status in OrderStatus:
        for extra in ({}, {"cancel_offered_at": ago(1)}, {"cancel_until": ahead(1)}):
            o = order(status, **extra)
            if order_rules.customer_may_cancel(o, NOW):
                to = S.CANCELLED if status in order_rules.NOT_PAID else S.REFUND_PENDING
                assert can_transition(status, to, A.CUSTOMER), status
            if order_rules.may_say_not_received(o, NOW):
                assert can_transition(status, S.DISPUTED, A.CUSTOMER), status
            if order_rules.shop_actions(o)["cannot_fulfil"] or order_rules.shop_actions(o)["reject"]:
                assert can_transition(status, S.REFUND_PENDING, A.RESTAURANT), status
            for move in order_rules.staff_moves(o):
                assert can_transition(status, move.to, A.STAFF), (status, move.to)


def test_the_team_is_offered_only_moves_that_end_somewhere():
    leg = order(S.IN_TRANSIT, leg_of="w1", vertical=Vertical.PARCEL)
    assert {m.to for m in order_rules.staff_moves(leg)} == {S.DELIVERED, S.CANCELLED}
    assert all(m.needs_confirmation for m in order_rules.staff_moves(leg) if m.to == S.DELIVERED)
    assert [m.to for m in order_rules.staff_moves(order(S.REFUND_PENDING))] == []
    assert S.PAID not in {m.to for s in OrderStatus for m in order_rules.staff_moves(order(s))}
    assert S.RIDER_ASSIGNED not in {m.to for s in OrderStatus for m in order_rules.staff_moves(order(s))}


def test_an_order_that_never_arrived_can_be_reported_for_two_days():
    done = {"completed_at": ago(60)}
    assert order_rules.may_say_not_received(order(S.COMPLETED, **done), NOW)
    assert not order_rules.may_say_not_received(order(S.COMPLETED, completed_at=ago(60 * 49)), NOW)
    assert not order_rules.may_say_not_received(order(S.COMPLETED, **done, dispute_until=ago(1)), NOW)
    assert not order_rules.may_say_not_received(order(S.IN_TRANSIT), NOW)


# ---- words -------------------------------------------------------------------------------------------------------


def event(to: OrderStatus, came_from: OrderStatus | None = None, *, at=NOW, by=A.SYSTEM, **metadata):
    return OrderEvent(
        id="e",
        order_id="o1",
        from_status=came_from,
        to_status=to,
        actor_type=by,
        actor_id="x",
        at=at,
        metadata=metadata,
    )


def test_times_are_nigerian_and_say_the_day_when_it_matters():
    assert wording.clock(NOW) == "1:00 PM"
    assert wording.at_time(NOW, NOW) == "at 1:00 PM"
    assert wording.at_time(NOW + timedelta(days=1), NOW) == "tomorrow at 1:00 PM"
    assert wording.about(NOW + timedelta(days=2), NOW) == "on 27 December at about 1:00 PM"
    assert wording.clock(datetime(2026, 12, 25, 23, 5, tzinfo=UTC)) == "12:05 AM"


def test_the_step_says_what_is_really_going_on():
    cooking = order(S.RIDER_ASSIGNED, rider_id="x")
    assert wording.progress(cooking) == (2, "Preparing your food, rider on the way")
    assert wording.progress(cooking.model_copy(update={"vertical": Vertical.GROCERY})) == (
        2,
        "Packing your order, rider on the way",
    )
    assert wording.progress(order(S.RIDER_ASSIGNED, rider_id="x", ready_at=ago(1)))[0] == 3
    assert wording.progress(order(S.READY_FOR_PICKUP, ready_at=ago(9), wait_told_at=ago(1))) == (
        3,
        "Finding a rider",
    )
    assert wording.progress(order(S.PREPARING, wait_told_at=ago(1))) == (2, "Finding a rider")
    assert wording.progress(parcel(S.RIDER_ASSIGNED, rider_id="x")) == (2, "Rider heading to pickup")
    # The rider is there: waiting for the food, or taking it.
    here = {"rider_id": "x", "arrived_at_shop_at": ago(1)}
    assert wording.progress(order(S.RIDER_ASSIGNED, **here)) == (2, "Preparing your food, rider waiting")
    taking = order(S.RIDER_ASSIGNED, ready_at=ago(1), **here)
    assert wording.progress(taking) == (3, "Rider is collecting your order")
    assert wording.progress(parcel(S.RIDER_ASSIGNED, **here)) == (2, "Rider is at the pickup")


def test_a_customer_reads_why_their_order_was_called_off():
    off = {"cancelled_at": NOW}
    by_shop = order(
        S.REFUND_PENDING, **off, cancelled_by="restaurant", cancellation_reason="The kitchen is closed."
    )
    assert wording.cancellation(by_shop, "customer") == {
        "by": "shop",
        "text": "Jollof Junction could not take your order: the kitchen is closed.",
    }
    late = order(S.REFUND_PENDING, **off, cancelled_by="system", cancellation_reason="restaurant_timeout")
    assert wording.cancellation(late, "customer")["text"] == "Jollof Junction did not answer in time."
    # What the team wrote stays with the team.
    ours = order(
        S.REFUND_PENDING, **off, cancelled_by="staff", cancellation_reason="Fraud check, see ticket 12"
    )
    assert "Fraud" not in wording.cancellation(ours, "customer")["text"]
    assert "Fraud" not in wording.cancellation(ours, "shop")["text"]
    assert "raud check" in wording.cancellation(ours, "team")["text"]
    # Orders from before this was kept: no guess about who did it.
    old = order(S.REFUNDED, **off, cancellation_reason="something typed long ago")
    assert wording.cancellation(old, "customer") == {"by": None, "text": "This order was cancelled."}
    # A refund for a missing dish does not make a delivered order a cancelled one.
    assert wording.cancellation(order(S.REFUND_PENDING, completed_at=ago(60)), "customer") is None


def test_a_customer_hears_the_reason_and_that_the_money_comes_back():
    by_shop = order(
        S.REFUND_PENDING, cancelled_at=NOW, cancelled_by="restaurant", cancellation_reason="no more goat"
    )
    title, body = wording.news_for_customer(by_shop, event(S.REFUND_PENDING, S.SUBMITTED_TO_RESTAURANT))
    assert title == "Order cancelled"
    assert body == "Jollof Junction could not take your order: no more goat. You get all your money back."


def test_who_calls_off_an_unpaid_order_is_not_told_so():
    """The checkout does it too, when something is changed after a payment that did not work: "Order cancelled" on the phone
    would then frighten somebody who is ordering the same things again."""
    off, called_off = {"cancelled_at": NOW}, event(S.CANCELLED, S.PENDING_PAYMENT)
    mine = order(S.CANCELLED, **off, cancelled_by="customer", cancellation_reason="Cancelled by customer")
    assert wording.news_for_customer(mine, called_off) is None
    for by in ("staff", "system"):
        theirs = order(S.CANCELLED, **off, cancelled_by=by, cancellation_reason="The shop closed for good")
        assert wording.news_for_customer(theirs, called_off) == (
            "Order cancelled",
            "Your order from Jollof Junction was cancelled",
        )


def test_the_customer_hears_that_their_money_arrived():
    """Until the shop answered, minutes later, nothing told them that the payment had worked."""
    now, sent = order(S.SUBMITTED_TO_RESTAURANT), event(S.SUBMITTED_TO_RESTAURANT, S.PAID)
    assert wording.news_for_customer(now, sent) == (
        "Payment received",
        "We sent your order to Jollof Junction",
    )
    # Friends who paid a part each hear it all together.
    group = now.model_copy(update={"group_order_id": "g1", "paid_by_shares": True})
    assert wording.news_for_customer(group, sent) is None
    # A package for later waits for its time; one for soon looks for its rider at once, and that notice says it.
    paid = event(S.PAID, S.PENDING_PAYMENT)
    assert wording.news_for_customer(parcel(S.PAID, scheduled_for=ahead(180)), paid) == (
        "Payment received",
        "A rider collects your package at 4:00 PM",
    )
    for soon in (None, ahead(20)):
        assert wording.news_for_customer(parcel(S.PAID, scheduled_for=soon), paid) is None
    _, body = wording.news_for_customer(parcel(S.READY_FOR_PICKUP), event(S.READY_FOR_PICKUP, S.PAID))
    assert body == "We have your payment and are finding a rider to collect your package"


def test_a_customer_never_reads_ready_when_their_rider_dropped_out():
    lost = order(S.READY_FOR_PICKUP, ready_at=ago(5))
    title, body = wording.news_for_customer(lost, event(S.READY_FOR_PICKUP, S.RIDER_ASSIGNED))
    assert title == "Finding another rider" and "Ready" not in title + body


def test_accepted_says_when_it_arrives():
    o = order(S.RESTAURANT_ACCEPTED, estimated_delivery_at=ahead(40))
    _, body = wording.news_for_customer(o, event(S.RESTAURANT_ACCEPTED, S.SUBMITTED_TO_RESTAURANT))
    assert body == "Jollof Junction is preparing your order. It should arrive at about 1:40 PM"
    collect = o.model_copy(update={"fulfillment": Fulfillment.PICKUP})
    _, body = wording.news_for_customer(collect, event(S.RESTAURANT_ACCEPTED, S.SUBMITTED_TO_RESTAURANT))
    assert body.endswith("It should be ready at about 1:40 PM")


def test_the_history_reads_like_a_story():
    o = order(S.IN_TRANSIT, rider_name="Musa")
    first = event(S.RIDER_ASSIGNED, S.PREPARING, rider_name="Tunde")
    assert wording.event_text(first, o) == "Tunde is your rider"
    lost = event(S.PREPARING, S.RIDER_ASSIGNED, rider_name="Tunde")
    assert wording.event_text(lost, o) == "Tunde could not continue. We looked for another rider"
    more = event(S.PREPARING, S.PREPARING, note="more_time", minutes=10)
    assert wording.is_note(more) and wording.event_text(more, o) == "Jollof Junction needs 10 more minutes"
    for status in OrderStatus:
        assert wording.event_text(event(status, S.DRAFT), o), status


@pytest.mark.parametrize("kind", get_args(ReportKind))
@pytest.mark.parametrize("collected", [False, True])
@pytest.mark.parametrize("what", ["order", "package", "waybill"])
def test_every_report_tells_the_rider_what_to_do(kind, collected, what):
    report = words_for(kind, collected=collected, package=what == "package", waybill=what == "waybill")
    assert report.title and report.next_step
    for words in (report.customer, report.shop):
        if words:
            assert "{" not in words[1].format(rider="Tunde", code="ABC123")
    if what != "order" and kind in ("customer_unreachable", "wrong_address", "customer_refused"):
        said = " ".join((report.title, report.next_step, *(report.customer or ())))
        assert "customer" not in said and "order" not in said  # there is a sender and a recipient
    if what == "waybill":  # nobody is told but our team, so nothing else is claimed
        assert report.customer is None
        assert "We asked" not in report.next_step and "We sent" not in report.next_step


def test_a_reason_is_what_was_chosen_and_what_was_typed():
    assert in_words("too_far", None) == "Too far away"
    assert in_words("bike_problem", " flat   tyre ") == "A problem with the bike: flat tyre"
    assert in_words("other", "my mother called") == "my mother called"
    assert in_words(None, None) is None
