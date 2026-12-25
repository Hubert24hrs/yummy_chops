"""What goes back to the customer, which part it is, and who bears it (domain/refunds.py and the postings of the ledger)."""

from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest

from gudmeal_api.domain.geo import GeoPoint
from gudmeal_api.domain.models import (
    DeliveryAddress,
    Fulfillment,
    Order,
    PriceBreakdown,
    PricedLine,
    Restaurant,
    Vertical,
    Voucher,
)
from gudmeal_api.domain.money import naira
from gudmeal_api.domain.order_state import OrderStatus
from gudmeal_api.domain.pricing import PricingConfig, check_prices, compute_parcel_price, compute_price
from gudmeal_api.domain.refunds import (
    ALL_BACK,
    IN_WORDS,
    SMALLER_ORDER,
    RefundConfig,
    RefundLine,
    RefundRule,
    by_hand,
    paid_parts,
    propose,
    share_of,
    spread,
    taken_by,
)
from gudmeal_api.errors import ValidationFailed
from gudmeal_api.ledger.ledger import order_completed, paid_all_the_same, refund_issued, validate_postings

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
HERE = GeoPoint(lat=6.45, lng=3.47)
CFG = PricingConfig()
RULES = CFG.refunds
SHOP = Restaurant(id="r1", name="Test Kitchen", slug="test-kitchen", location=HERE, address="1 Test St")
VOUCHERS = {
    "none": None,
    "food, ours": ("platform", "subtotal"),
    "food, the shop's": ("restaurant", "subtotal"),
    "delivery, ours": ("platform", "delivery_fee"),
    "delivery, the shop's": ("restaurant", "delivery_fee"),
}


def line(name: str, price: int, quantity: int = 1) -> PricedLine:
    return PricedLine(
        item_id=name, name=name, quantity=quantity, unit_price_kobo=price, line_total_kobo=price * quantity
    )


def order(voucher: str = "none", *, completed: bool = True, **fields) -> Order:
    """Two plates of jollof and a drink, 5 km away."""
    lines = [line("Jollof rice", naira("3333.33"), 2), line("Zobo", naira(700))]
    given = VOUCHERS[voucher]
    priced = compute_price(
        lines=lines,
        restaurant=SHOP,
        fulfillment=Fulfillment.DELIVERY,
        distance_km=5.0,
        cfg=CFG,
        now=NOW,
        voucher=given
        and Voucher(
            code="TEST",
            kind="fixed",
            value=naira(500),
            funded_by=given[0],
            target=given[1],
            valid_from=NOW - timedelta(days=1),
            valid_until=NOW + timedelta(days=1),
        ),
    )
    return Order(
        **{
            "id": "o1",
            "short_code": "ABC123",
            "customer_id": "c1",
            "restaurant_id": "r1",
            "restaurant_name": "Test Kitchen",
            "restaurant_location": HERE,
            "status": OrderStatus.COMPLETED if completed else OrderStatus.PREPARING,
            "fulfillment": Fulfillment.DELIVERY,
            "lines": lines,
            "breakdown": priced.breakdown,
            "settlement": priced.settlement,
            "delivery_address": DeliveryAddress(label="Home", line1="5 Admiralty Way", location=HERE),
            "quote_id": "q1",
            "rider_id": "rider1" if completed else None,
            "accepted_at": NOW,
            "completed_at": NOW if completed else None,
            "created_at": NOW,
            "updated_at": NOW,
        }
        | fields
    )


def parcel(**fields) -> Order:
    priced = compute_parcel_price(distance_km=4.0, size="small", cfg=CFG)
    return order(
        **{
            "vertical": Vertical.PARCEL,
            "lines": [],
            "breakdown": priced.breakdown,
            "settlement": priced.settlement,
        }
        | fields
    )


def book(*transactions) -> Counter:
    """What is left on each account: debits less credits."""
    left: Counter = Counter()
    for postings in transactions:
        validate_postings(postings)
        for p in postings:
            left[p.account] += p.amount_kobo if p.direction == "debit" else -p.amount_kobo
    return Counter({account: kobo for account, kobo in left.items() if kobo})


def refund(o: Order, plan) -> list:
    return refund_issued(
        provider="paystack",
        amount_kobo=plan.amount_kobo,
        stage="after_completion",
        liability=plan.liability,
        restaurant_id=o.restaurant_id,
        parts=plan.parts,
        order=o,
    )


@pytest.mark.parametrize("voucher", VOUCHERS)
def test_the_parts_are_all_that_was_paid(voucher):
    o = order(voucher)
    parts = paid_parts(o)
    assert sum(parts.values()) == o.breakdown.total_kobo
    assert parts["food"] == naira("7366.66") - (naira(500) if voucher.startswith("food") else 0)
    fee = o.breakdown.delivery_fee_kobo
    assert parts["delivery"] == fee - (naira(500) if voucher.startswith("delivery") else 0)
    assert parts["vat"] == o.breakdown.vat_kobo


def test_a_package_has_no_food():
    o = parcel()
    parts = paid_parts(o)
    assert parts["food"] == 0 and sum(parts.values()) == o.breakdown.total_kobo
    assert propose(o, "missing_item", RULES).liability == "platform"  # there is no shop to bear it


@pytest.mark.parametrize("reason", sorted(ALL_BACK))
@pytest.mark.parametrize("voucher", VOUCHERS)
def test_an_order_that_never_arrives_is_paid_back_in_full(reason, voucher):
    o = order(voucher, completed=False)
    plan = propose(o, reason, RULES)
    assert plan.amount_kobo == o.breakdown.total_kobo and plan.liability == "platform"
    assert plan.parts == {k: v for k, v in paid_parts(o).items() if v}


def test_only_the_missing_things_go_back_with_their_share_of_the_voucher():
    o = order("food, ours")
    one = propose(o, "missing_item", RULES, lines=[RefundLine(line=0, quantity=1)])
    # ₦500 off ₦7,366.66: a plate for ₦3,333.33 was paid with ₦3,107.09.
    assert one.parts == {"food": naira("3107.09")} and one.liability == "restaurant" and not one.auto
    drink = propose(o, "wrong_item", RULES, lines=[RefundLine(line=1, quantity=1)])
    everything = propose(
        o, "missing_item", RULES, lines=[RefundLine(line=0, quantity=2), RefundLine(line=1, quantity=1)]
    )
    assert everything.amount_kobo == paid_parts(o)["food"]
    assert abs(2 * one.amount_kobo + drink.amount_kobo - everything.amount_kobo) <= 1  # half a kobo a plate


def test_nothing_is_paid_back_twice():
    o = order()
    first = propose(o, "missing_item", RULES, lines=[RefundLine(line=0, quantity=2)])
    taken = taken_by(o, [first.model_dump()])
    with pytest.raises(ValidationFailed, match="Jollof rice was refunded already"):
        propose(o, "quality", RULES, taken=taken, lines=[RefundLine(line=0, quantity=1)])
    with pytest.raises(ValidationFailed, match="Only 2 × Jollof"):
        propose(o, "quality", RULES, lines=[RefundLine(line=0, quantity=3)])
    with pytest.raises(ValidationFailed, match="not in this order"):
        propose(o, "quality", RULES, lines=[RefundLine(line=2, quantity=1)])
    # All of it, although a part went back already: only the rest.
    rest = propose(o, "not_delivered", RULES, taken=taken)
    assert rest.amount_kobo == o.breakdown.total_kobo - first.amount_kobo
    done = taken_by(o, [first.model_dump(), rest.model_dump()])
    with pytest.raises(ValidationFailed, match="refunded already"):
        by_hand(o, "other", 1, RULES, taken=done)


def test_a_late_delivery_gives_the_delivery_back_with_its_vat():
    o = order()
    plan = propose(o, "late_delivery", RULES)
    paid = paid_parts(o)
    assert set(plan.parts) == {"delivery", "vat"} and plan.parts["delivery"] == paid["delivery"]
    assert 0 < plan.parts["vat"] < paid["vat"]
    assert plan.parts["vat"] == round(paid["vat"] * paid["delivery"] / (paid["delivery"] + paid["service"]))


def test_an_amount_typed_by_hand_is_taken_from_what_it_is_about():
    o = order()
    paid = paid_parts(o)
    food = by_hand(o, "other", naira(1000), RULES)
    assert food.parts == {"food": naira(1000)}
    late = by_hand(o, "late_delivery", naira(300), RULES)
    assert late.parts == {"delivery": naira(300)}
    more = by_hand(o, "late_delivery", paid["delivery"] + naira(1000), RULES)
    assert more.parts["delivery"] == paid["delivery"] and sum(more.parts.values()) == more.amount_kobo
    with pytest.raises(ValidationFailed, match="At most"):
        by_hand(o, "other", o.breakdown.total_kobo + 1, RULES)
    with pytest.raises(ValidationFailed):
        by_hand(o, "other", 0, RULES)
    # The amount of the rules, typed: the plan of the rules.
    exact = propose(o, "late_delivery", RULES)
    assert by_hand(o, "late_delivery", exact.amount_kobo, RULES) == exact


def test_a_refund_from_before_the_parts_were_kept_counts_too():
    o = order()
    paid = paid_parts(o)
    taken = taken_by(o, [{"amount_kobo": paid["food"] + 5, "parts": None, "lines": None}])
    assert taken.parts["food"] == paid["food"] and taken.parts["delivery"] == 5
    assert propose(o, "missing_item", RULES, taken=taken).amount_kobo == 0


def test_a_groups_refund_keeps_its_parts():
    o = order()
    parts = paid_parts(o)
    total = o.breakdown.total_kobo
    amounts = [total // 3, total // 3, total - 2 * (total // 3)]
    shares = share_of(parts, amounts)
    assert [sum(s.values()) for s in shares] == amounts
    assert sum((Counter(s) for s in shares), Counter()) == Counter(parts)
    assert spread(5, {}) == {"food": 5}  # nothing known about it: never lost


# ---- who gets paid although the order came to nothing ---------------------------------------------------------


def test_the_shop_that_cooked_and_the_rider_who_came_are_paid():
    o = order(completed=False, ready_at=NOW)
    earning, pay = o.settlement.restaurant_earning_kobo, o.settlement.rider_pay_kobo
    plan = propose(o, "cancelled_after_preparation", RULES)
    assert (plan.shop_kobo, plan.rider_kobo) == (earning, 0) and not plan.auto
    came = o.model_copy(update={"rider_id": "rider1", "arrived_at_shop_at": NOW})
    assert propose(came, "cancelled_after_preparation", RULES).rider_kobo == pay
    on_the_way = o.model_copy(update={"rider_id": "rider1"})
    assert propose(on_the_way, "cancelled_after_preparation", RULES).rider_kobo == 0
    never = came.model_copy(update={"picked_up_at": NOW})
    plan = propose(never, "not_delivered", RULES)
    assert (plan.shop_kobo, plan.rider_kobo) == (earning, 0)
    transaction = paid_all_the_same(restaurant_id="r1", shop_kobo=earning, rider_id="rider1", rider_kobo=pay)
    assert book(transaction) == Counter(
        {
            "expense:compensation": earning + pay,
            "liability:restaurant:r1": -earning,
            "liability:rider:rider1": -pay,
        }
    )


def test_without_a_rider_the_shop_is_paid_once_the_food_was_ready():
    o = order(completed=False)
    assert propose(o, "no_rider", RULES).shop_kobo == 0
    ready = o.model_copy(update={"ready_at": NOW})
    assert propose(ready, "no_rider", RULES).shop_kobo == o.settlement.restaurant_earning_kobo
    assert propose(ready, "no_rider", RULES).auto
    for reason in ("shop_rejected", "shop_cannot_fulfil", "customer_cancelled"):
        assert propose(ready, reason, RULES).shop_kobo == 0
    assert propose(order(), "not_delivered", RULES).shop_kobo == 0  # completed: it was paid already


def test_a_rider_who_came_for_a_package_is_paid():
    o = parcel(completed_at=None, accepted_at=None, rider_id="rider1", picked_up_at=NOW)
    plan = propose(o, "cancelled_after_preparation", RULES)
    assert (plan.shop_kobo, plan.rider_kobo) == (0, o.settlement.rider_pay_kobo)


# ---- the books ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("voucher", VOUCHERS)
def test_a_shop_at_fault_gives_back_what_it_earned_and_no_fees(voucher):
    o = order(voucher)
    plan = propose(o, "quality", RULES)
    food = paid_parts(o)["food"]
    before = book(order_completed(o))
    after = book(order_completed(o), refund(o, plan))
    assert plan.amount_kobo == food and after["cash:paystack"] == -food
    # Its earning on the food is gone; a discount it gave on the delivery was its own to give.
    own = naira(500) if voucher == "delivery, the shop's" else 0
    assert after["liability:restaurant:r1"] == own
    assert after["revenue:commission"] == 0
    assert after["expense:promotions"] == (naira(500) if voucher == "delivery, ours" else 0)
    for account in ("revenue:service_fee", "liability:vat", "liability:rider:rider1", "expense:refunds"):
        assert after[account] == before[account]


@pytest.mark.parametrize(
    ("voucher", "liability", "reason"),
    [
        (voucher, liability, reason)
        for voucher in VOUCHERS
        for liability in ("restaurant", "platform")
        for reason in ("quality", "late_delivery", "not_delivered", "other")
    ],
)
def test_every_refund_balances_and_leaves_no_fee_behind(voucher, liability, reason):
    o = order(voucher)
    plan = propose(o, reason, RULES).model_copy(update={"liability": liability})
    done = [order_completed(o), refund(o, plan)]
    assert book(*done)["cash:paystack"] == -plan.amount_kobo
    if plan.amount_kobo == o.breakdown.total_kobo:
        left = book(*done)
        assert left["revenue:service_fee"] == 0 and left["liability:vat"] == 0
        assert left["liability:rider:rider1"] == -o.settlement.rider_pay_kobo  # they brought it


@pytest.mark.parametrize("voucher", VOUCHERS)
def test_a_refund_in_small_steps_ends_where_one_does(voucher):
    o = order(voucher)
    food = paid_parts(o)["food"]
    steps, taken = [], []
    for kobo in (1, 99_999, food - 100_000):
        plan = by_hand(o, "quality", kobo, RULES, taken=taken_by(o, taken))
        steps.append(refund(o, plan))
        taken.append(plan.model_dump())
    left, whole = book(*steps), book(refund(o, propose(o, "quality", RULES)))
    for account in whole:
        assert abs(left[account] - whole[account]) <= 2, account  # each step is rounded


@pytest.mark.parametrize("voucher", VOUCHERS)
def test_what_a_discount_was_for_is_known_of_old_orders_too(voucher):
    """The version before did not write it down. Read as "on the food", a delivery that was free would be paid back."""
    now = order(voucher).breakdown
    old = now.model_dump(exclude={"delivery_discount_kobo"})
    assert PriceBreakdown.model_validate(old) == now


def test_an_old_refund_is_booked_as_it_was():
    old = {"provider": "paystack", "amount_kobo": 700, "stage": "after_completion", "restaurant_id": "r1"}
    assert book(refund_issued(liability="restaurant", **old))["liability:restaurant:r1"] == 700
    assert book(refund_issued(liability="platform", **old))["expense:refunds"] == 700
    # Parts that are not the amount are not trusted.
    odd = refund_issued(liability="platform", parts={"vat": 3}, order=order(), **old)
    assert book(odd) == Counter({"expense:refunds": 700, "cash:paystack": -700})


# ---- the owner's settings -------------------------------------------------------------------------------------


def test_the_rules_can_be_changed_but_not_against_a_customer_who_got_nothing():
    cfg = PricingConfig(refunds={"rules": {"late_delivery": {"food": 0, "delivery": 50, "fees": 0}}})
    check_prices(cfg)
    # The others are ours. For something that was sold out there is none: what the order costs less goes back.
    assert set(cfg.refunds.rules) == set(IN_WORDS) - {SMALLER_ORDER}
    o = order()
    half = propose(o, "late_delivery", cfg.refunds)
    assert half.parts["delivery"] == round(paid_parts(o)["delivery"] / 2)
    bad = PricingConfig(refunds=RefundConfig(rules={"shop_timeout": RefundRule(food=90)}))
    with pytest.raises(ValidationFailed, match="The shop did not answer in time"):
        check_prices(bad)
