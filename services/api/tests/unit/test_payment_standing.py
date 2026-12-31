"""How the money of one payment stands with its order (services/payments.py): what the customer's bank takes counts first for
what we owed them apart from the order, and then for the order's price."""

from types import SimpleNamespace

import pytest

from gudmeal_api.ledger.tables import PaymentRecord, RefundRecord
from gudmeal_api.services.payments import _divided, _standing


def order(*sold_out: int):
    changes = [SimpleNamespace(refund_kobo=kobo, member_uid=None) for kobo in sold_out]
    return SimpleNamespace(payment=SimpleNamespace(reference="ref-1"), changes=changes)


def payment(kobo: int = 1_000, *, refunded: int = 0, number: int = 1) -> PaymentRecord:
    return PaymentRecord(
        id=f"p{number}", reference=f"ref-{number}", purpose="order", amount_kobo=kobo, refunded_kobo=refunded
    )


def row(code: str, kobo: int, status: str = "succeeded") -> RefundRecord:
    return RefundRecord(reason_code=code, amount_kobo=kobo, status=status)


def stands(rows, *, of=None, pays: PaymentRecord | None = None, **how) -> tuple[int, int, int, int]:
    s = _standing(pays or payment(), of or order(), (), rows, **how)
    assert s.off == min(s.price, s.ours + s.bank) and min(s.price, s.ours, s.bank, s.owed) >= 0
    return s.price, s.ours, s.bank, s.owed


@pytest.mark.parametrize(
    ("bank", "for_the_order", "owed"),
    [(0, 0, 300), (100, 0, 200), (300, 0, 0), (450, 150, 0), (1_000, 700, 0)],
)
def test_what_was_sold_out_comes_first(bank, for_the_order, owed):
    rows = [row("chargeback", bank)] if bank else []
    assert stands(rows, of=order(200, 100)) == (700, 0, for_the_order, owed)


def test_what_went_back_or_is_on_its_way_is_not_owed_any_more():
    for status in ("approved", "processing", "needs_attention", "failed", "succeeded"):
        assert stands([row("item_removed", 300, status)], of=order(300)) == (700, 0, 0, 0)
        assert stands([row("item_removed", 300, status), row("chargeback", 1_000)], of=order(300)) == (
            700,
            0,
            700,
            0,
        )
    for status in ("rejected", "called_off"):
        assert stands([row("item_removed", 300, status)], of=order(300)) == (700, 0, 0, 300)


def test_our_own_refunds_of_the_order():
    asked, made = row("late_delivery", 100, "requested"), row("other", 250)
    assert stands([asked, made]) == (1_000, 350, 0, 0)
    assert stands([asked, made], made=True) == (1_000, 250, 0, 0)
    assert stands([asked, made, row("chargeback", 1_000)], made=True) == (1_000, 250, 1_000, 0)


@pytest.mark.parametrize("why", ["late_payment", "payment_mismatch"])
def test_money_that_never_paid_for_the_order(why):
    """Also when that refund was called off: the bank had taken a part of it, and the rest is still owed."""
    assert stands([row(why, 1_000, "called_off"), row("chargeback", 400)]) == (0, 0, 0, 600)
    assert stands([row(why, 1_000, "called_off"), row("chargeback", 400), row(why, 600, "approved")]) == (
        0,
        0,
        0,
        0,
    )


def test_another_payment_of_the_same_order():
    second = payment(number=2)
    assert stands([row("chargeback", 1_000)], pays=second) == (0, 0, 0, 0)
    assert stands([row("duplicate_payment", 1_000, "called_off")], pays=second) == (0, 0, 0, 1_000)


def test_a_charge_for_several_orders():
    """What they still have, then what is on its way back, and only then what we had given back. All of it is written down
    somewhere."""
    first, second = payment(600, number=1), payment(400, number=2)
    none = {"p1": 0, "p2": 0}
    assert _divided(1_000, [first, second], none) == {"p1": 600, "p2": 400}
    assert _divided(700, [first, second], none) == {"p1": 600, "p2": 100}
    away = {"p1": 500, "p2": 0}
    assert _divided(450, [first, second], away) == {"p1": 100, "p2": 350}
    assert _divided(700, [first, second], away) == {"p1": 300, "p2": 400}
    assert _divided(300, [first, second], {"p1": 600, "p2": 400}) == {"p1": 300, "p2": 0}
    first.refunded_kobo = 600
    assert _divided(400, [first, second], none) == {"p1": 0, "p2": 400}
    assert _divided(1_000, [first, second], none) == {"p1": 600, "p2": 400}
    second.refunded_kobo = 400
    assert _divided(1_050, [first, second], none) == {"p1": 600, "p2": 450}
