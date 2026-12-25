"""Money rules that need no server: refunds and payouts in the ledger, whose account is whose, and an order's status
never saying something else than its money."""

from datetime import UTC, datetime

import pytest

from gudmeal_api.domain.geo import GeoPoint
from gudmeal_api.domain.models import (
    Fulfillment,
    Order,
    PaymentSummary,
    PriceBreakdown,
    SettlementTerms,
    Vertical,
)
from gudmeal_api.domain.order_state import ActorType, OrderStatus, can_transition
from gudmeal_api.errors import InvalidTransition
from gudmeal_api.ledger.ledger import (
    _owner,
    carrier_account,
    payout_made,
    refund_issued,
    rider_account,
    validate_postings,
)
from gudmeal_api.services.orders import OrderService

S = OrderStatus
A = ActorType
NOW = datetime(2026, 11, 15, 12, tzinfo=UTC)


def _order(*, status: OrderStatus, pay_status: str = "paid", **changes) -> Order:
    return Order(
        id="o1",
        short_code="ABC123",
        vertical=Vertical.FOOD,
        customer_id="c1",
        restaurant_id="r1",
        restaurant_name="R",
        restaurant_location=GeoPoint(lat=6.4, lng=3.4),
        status=status,
        fulfillment=Fulfillment.DELIVERY,
        lines=[],
        breakdown=PriceBreakdown(subtotal_kobo=900_000, delivery_fee_kobo=100_000, total_kobo=1_000_000),
        settlement=SettlementTerms(
            commission_bps=1500, commission_kobo=135_000, restaurant_earning_kobo=765_000
        ),
        quote_id="q1",
        payment=PaymentSummary(provider="paystack", status=pay_status),  # type: ignore[arg-type]
        created_at=NOW,
        updated_at=NOW,
    ).model_copy(update=changes)


def _move(order: Order, to: OrderStatus, actor: ActorType = A.STAFF) -> None:
    OrderService.build_transition(order, to, actor_type=actor, actor_id="x", reason="test", patch={}, now=NOW)


@pytest.mark.parametrize(
    ("stage", "liability", "who_bears_it"),
    [
        ("before_completion", "platform", "liability:customer_funds"),
        ("before_completion", "restaurant", "liability:customer_funds"),
        ("after_completion", "restaurant", "liability:restaurant:r1"),
        ("after_completion", "platform", "expense:refunds"),
    ],
)
def test_a_refund_leaves_the_provider_the_customer_paid_with(stage, liability, who_bears_it):
    postings = refund_issued(
        provider="paystack", amount_kobo=7, stage=stage, liability=liability, restaurant_id="r1"
    )
    validate_postings(postings)
    assert {(p.account, p.direction) for p in postings} == {
        (who_bears_it, "debit"),
        ("cash:paystack", "credit"),
    }


def test_payouts_lower_what_we_owe():
    for owner in ("restaurant", "rider", "carrier"):
        postings = payout_made(owner, "x1", 500)
        validate_postings(postings)
        assert {(p.account, p.direction) for p in postings} == {
            (f"liability:{owner}:x1", "debit"),
            ("cash:bank", "credit"),
        }


def test_owned_accounts_record_their_owner():
    assert _owner(rider_account("demo-rider-1")) == ("rider", "demo-rider-1")
    assert _owner(carrier_account("bus-1")) == ("carrier", "bus-1")
    assert _owner("liability:restaurant:r1") == ("restaurant", "r1")
    assert _owner("liability:customer_funds") == (None, None)
    assert _owner("receivable:other:x") == (None, None)


def test_nothing_reaches_a_shop_before_it_is_paid():
    for actor in A:
        assert not can_transition(S.PENDING_PAYMENT, S.SUBMITTED_TO_RESTAURANT, actor)
    assert can_transition(S.PENDING_PAYMENT, S.PAID, A.SYSTEM)
    assert not any(can_transition(S.PENDING_PAYMENT, S.PAID, actor) for actor in A if actor != A.SYSTEM)


def test_a_paid_order_is_refunded_never_just_cancelled():
    for status in (S.SUBMITTED_TO_RESTAURANT, S.RESTAURANT_ACCEPTED, S.PREPARING):
        assert not any(can_transition(status, S.CANCELLED, actor) for actor in A)
        _move(_order(status=status), S.REFUND_PENDING)
    # These steps exist for a waybill's rider jobs, which hold no money of their own.
    for status in (S.READY_FOR_PICKUP, S.RIDER_ASSIGNED, S.PICKED_UP, S.IN_TRANSIT):
        with pytest.raises(InvalidTransition, match="refunded rather than cancelled"):
            _move(_order(status=status), S.CANCELLED)
        leg = _order(status=status, leg_of="w1", leg_kind="first_mile")
        assert leg.is_leg
        _move(leg, S.CANCELLED)
    with pytest.raises(InvalidTransition, match="cancel it instead"):
        _move(_order(status=S.READY_FOR_PICKUP, leg_of="w1", leg_kind="first_mile"), S.REFUND_PENDING)
    _move(_order(status=S.PENDING_PAYMENT, pay_status="pending"), S.CANCELLED)  # nothing was paid
