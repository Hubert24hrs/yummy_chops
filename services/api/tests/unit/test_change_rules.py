"""Something is sold out after the order (domain/changes.py, `pricing.after_change`): what the order is and costs then, what
goes back, and who still has to do something."""

import random
from datetime import timedelta

import pytest
from test_refund_rules import NOW, SHOP, VOUCHERS, book, line, order

from gudmeal_api.domain.changes import (
    called_off_while_asking,
    choices,
    decided,
    ends_the_order,
    find,
    next_step,
    owes,
    without,
)
from gudmeal_api.domain.models import Fulfillment, Order, OrderChange, PricedLine
from gudmeal_api.domain.money import apply_bps, naira
from gudmeal_api.domain.order_rules import may_change_items, open_changes, shop_actions, staff_moves
from gudmeal_api.domain.order_state import OrderStatus
from gudmeal_api.domain.pricing import PricingConfig, after_change, compute_price, split_bill
from gudmeal_api.domain.refunds import paid_parts, parts_of, propose
from gudmeal_api.errors import ValidationFailed
from gudmeal_api.ledger.ledger import order_completed

S = OrderStatus
SOON = NOW + timedelta(minutes=8)


def cooking(voucher: str = "none", **fields) -> Order:
    """Two plates of jollof (₦3,333.33 each) and a zobo (₦700), which the shop is cooking."""
    return order(voucher, completed=False, **fields)


def change(of: Order, at: int, quantity: int | None = None, offer: PricedLine | None = None, **fields):
    gone = of.lines[at]
    return OrderChange(
        **{
            "id": f"c{at}",
            "line": at,
            "item_id": gone.item_id,
            "name": gone.name,
            "quantity": quantity or gone.quantity,
            "replacement": offer,
            "asked_at": NOW,
            "asked_by": "kitchen",
            "answer_by": SOON,
        }
        | fields
    )


def after(of: Order, fields: dict) -> Order:
    return Order.model_validate({**of.model_dump(), **fields})


class TestPrice:
    @pytest.mark.parametrize("voucher", VOUCHERS)
    @pytest.mark.parametrize("left", [["Jollof rice"], ["Zobo"], ["one plate", "Zobo"]])
    def test_it_costs_less_and_still_adds_up(self, voucher, left):
        o = cooking(voucher)
        lines = {"Jollof rice": o.lines[0], "Zobo": o.lines[1], "one plate": line("Jollof rice", 333333)}
        now = after_change(o.breakdown, o.settlement, [lines[name] for name in left])
        b, s, before = now.breakdown, now.settlement, o.breakdown
        assert b.total_kobo == (
            b.subtotal_kobo
            + b.delivery_fee_kobo
            + b.service_fee_kobo
            + b.small_order_fee_kobo
            + b.vat_kobo
            - b.discount_kobo
        )
        assert b.subtotal_kobo == sum(lines[name].line_total_kobo for name in left)
        assert b.delivery_fee_kobo == before.delivery_fee_kobo  # somebody still brings it
        assert b.delivery_discount_kobo == before.delivery_discount_kobo
        for fee in ("subtotal", "service_fee", "small_order_fee", "vat", "discount", "total"):
            assert 0 <= getattr(b, f"{fee}_kobo") <= getattr(before, f"{fee}_kobo"), fee
        # What goes back is worked out part by part, and is what it costs less.
        back = {part: kobo - parts_of(b)[part] for part, kobo in paid_parts(o).items()}
        assert min(back.values()) >= 0 and back["delivery"] == 0
        assert sum(back.values()) == before.total_kobo - b.total_kobo
        # The shop earns what it still sells, and every kobo of the discount is somebody's.
        assert s.commission_kobo == apply_bps(b.subtotal_kobo, o.settlement.commission_bps)
        assert s.restaurant_earning_kobo >= 0
        assert (
            s.restaurant_earning_kobo + s.commission_kobo + s.restaurant_funded_discount_kobo
            == b.subtotal_kobo
        )
        assert s.restaurant_funded_discount_kobo + s.platform_funded_discount_kobo == b.discount_kobo
        assert s.rider_pay_kobo == o.settlement.rider_pay_kobo

    @pytest.mark.parametrize("voucher", VOUCHERS)
    def test_the_books_balance_when_the_smaller_order_completes(self, voucher):
        o = cooking(voucher)
        smaller = without(o, change(o, 0, 1))
        assert smaller is not None
        done = after(o, {"breakdown": smaller.breakdown, "settlement": smaller.settlement, "rider_id": "r"})
        left = book(order_completed(done))
        assert left["liability:customer_funds"] == smaller.breakdown.total_kobo
        assert smaller.breakdown.total_kobo + smaller.refund_kobo == o.breakdown.total_kobo

    def test_the_fees_shrink_with_the_food(self):
        cfg = PricingConfig()
        lines = [line("Jollof", naira(6000)), line("Zobo", naira(2000))]
        o = cooking(lines=lines)
        priced = compute_price(
            lines=lines,
            restaurant=SHOP,
            fulfillment=Fulfillment.DELIVERY,
            distance_km=5.0,
            cfg=cfg,
            now=NOW,
        )
        o = after(o, {"breakdown": priced.breakdown, "settlement": priced.settlement})
        smaller = without(o, change(o, 1))
        assert smaller is not None
        assert smaller.refund_parts["food"] == naira(2000)
        assert smaller.refund_parts["service"] == priced.breakdown.service_fee_kobo // 4
        assert smaller.refund_parts["vat"] == pytest.approx(smaller.refund_parts["service"] * 0.075, abs=1)
        assert smaller.refund_kobo > naira(2000)

    def test_a_friend_never_gets_back_more_than_they_paid(self):
        """Everybody pays their own share, and what one of them ordered is sold out: also with odd prices, and when nothing
        else is shared (they collect it)."""
        cfg, rnd = PricingConfig(), random.Random(7)
        for _ in range(3000):
            prices = {f"m{i}": rnd.randrange(300, 9000, 50) * 100 for i in range(rnd.choice([2, 3, 4]))}
            lines = [line(who, price) for who, price in prices.items()]
            paid = compute_price(
                lines=lines,
                restaurant=SHOP,
                fulfillment=Fulfillment.PICKUP,
                distance_km=None,
                cfg=cfg,
                now=NOW,
            )
            left = after_change(paid.breakdown, paid.settlement, lines[1:])
            back = paid.breakdown.total_kobo - left.breakdown.total_kobo
            theirs = split_bill(prices, paid.breakdown.total_kobo)["m0"]
            assert theirs - 3 <= back <= theirs, prices

    def test_parts_of_a_kobo_stay_with_the_order(self):
        """After several changes they can add up: the payment has nothing left for them."""
        o = cooking()
        gone = change(o, 1)
        whole = without(o, gone)
        assert whole is not None
        capped = without(o, gone, most=whole.refund_kobo - 2)
        assert capped is not None and capped.refund_kobo == whole.refund_kobo - 2
        assert sum(capped.refund_parts.values()) == capped.refund_kobo
        b = capped.breakdown
        assert b.total_kobo == whole.breakdown.total_kobo + 2
        assert b.service_fee_kobo == whole.breakdown.service_fee_kobo + 2
        assert without(o, gone, most=0) == whole  # more than that is not a matter of rounding

    def test_two_steps_give_back_as_much_as_one(self):
        o = cooking("food, ours")
        first = without(o, change(o, 0, 1))
        assert first is not None
        then = after(o, {"lines": first.lines, "breakdown": first.breakdown, "settlement": first.settlement})
        second = without(then, change(then, 1))
        assert second is not None
        at_once = after_change(o.breakdown, o.settlement, second.lines)
        assert first.refund_kobo + second.refund_kobo == pytest.approx(
            o.breakdown.total_kobo - at_once.breakdown.total_kobo, abs=4
        )

    def test_a_shop_never_owes_for_its_own_discount(self):
        """It paid for the delivery with a voucher, and hardly anything of the food is left: we bear what it can't."""
        o = cooking("delivery, the shop's")
        now = after_change(o.breakdown, o.settlement, [line("Pepper", naira(100))])
        s = now.settlement
        assert s.restaurant_earning_kobo == 0
        assert s.restaurant_funded_discount_kobo == naira(100) - s.commission_kobo
        assert (
            s.platform_funded_discount_kobo == o.breakdown.discount_kobo - s.restaurant_funded_discount_kobo
        )

    def test_it_is_never_dearer_and_never_empty(self):
        o = cooking()
        with pytest.raises(ValidationFailed):
            after_change(o.breakdown, o.settlement, [*o.lines, line("Fanta", 100)])
        with pytest.raises(ValidationFailed):
            after_change(o.breakdown, o.settlement, [])


class TestDecision:
    def test_a_line_goes_and_the_others_move_up(self):
        o = cooking(lines=[line("Jollof", 300000), line("Zobo", 70000), line("Moi moi", 50000)])
        o = after(o, {"breakdown": o.breakdown.model_copy(update={"subtotal_kobo": 420000})})
        first, last = change(o, 0), change(o, 2)
        o = after(o, {"changes": [first, last], "stock_taken": {"Jollof": 1, "Moi moi": 1}})
        left = without(o, first)
        assert left is not None and [x.name for x in left.lines] == ["Zobo", "Moi moi"]
        now = after(o, decided(o, first, left, replaced=False, by="customer", now=NOW))
        gone, waiting = now.changes
        assert (gone.state, gone.answered_by, gone.answered_at) == ("removed", "customer", NOW)
        assert gone.refund_kobo == left.refund_kobo == sum(gone.refund_parts.values()) > 0
        assert waiting.state == "waiting"
        assert (
            waiting.line == 1 and now.lines[waiting.line].name == waiting.name
        )  # not the last place any more
        assert now.stock_taken == {
            "Jollof": 0,
            "Moi moi": 1,
        }  # what was not there never goes back to the count
        assert open_changes(now) == [waiting]

    def test_only_some_of_them_are_there(self):
        o = cooking()
        left = without(o, change(o, 0, 1))
        assert left is not None
        assert [(x.name, x.quantity, x.line_total_kobo) for x in left.lines] == [
            ("Jollof rice", 1, 333333),
            ("Zobo", 1, 70000),
        ]

    def test_what_the_shop_offers_takes_its_place(self):
        o = cooking()
        fanta = line("Fanta", 60000)
        swap = change(o, 1, offer=fanta)
        left = without(o, swap, replaced=True)
        assert left is not None and [x.name for x in left.lines] == ["Jollof rice", "Fanta"]
        assert left.refund_parts["food"] == 10000
        now = after(o, decided(o, swap, left, replaced=True, by="customer", now=NOW, taken={"Fanta": 1}))
        assert now.changes[0].state == "accepted" and now.stock_taken == {"Fanta": 1}
        # One of two plates: what comes instead goes to the end, and nobody loses their place.
        part = change(o, 0, 1, offer=line("Fried rice", 333333))
        left = without(o, part, replaced=True)
        assert left is not None and left.refund_kobo == 0
        assert [(x.name, x.quantity) for x in left.lines] == [
            ("Jollof rice", 1),
            ("Zobo", 1),
            ("Fried rice", 1),
        ]

    def test_with_the_last_thing_gone_there_is_no_order(self):
        o = cooking(lines=[line("Zobo", 70000)])
        only = change(o, 0, offer=line("Fanta", 60000))
        assert without(o, only) is None
        assert [c["answer"] for c in choices(o, only)] == ["accept", "cancel_order"]
        ended = after(o, ends_the_order(o, only, by="nobody", now=NOW))
        assert ended.changes[0].state == "order_cancelled" and ended.change_due_at is None

    def test_what_the_customer_can_choose(self):
        o = cooking()
        found = choices(o, change(o, 1, offer=line("Fanta", 60000)))
        assert [c["answer"] for c in found] == ["accept", "remove", "cancel_order"]
        accept, remove, cancel = (c["refund_kobo"] for c in found)
        assert 0 < accept < remove < cancel == o.breakdown.total_kobo
        assert [c["answer"] for c in choices(o, change(o, 1))] == ["remove", "cancel_order"]

    def test_the_next_step(self):
        o = cooking()
        waiting = change(o, 0)
        paid_back = change(o, 1, state="removed", answered_at=NOW, refund_kobo=100, refund_id="r1")
        owed = paid_back.model_copy(update={"refund_id": None})
        assert next_step([]) is None and next_step([paid_back]) is None
        assert next_step([waiting, paid_back]) == SOON
        assert owes(owed) and not owes(paid_back) and not owes(waiting)
        assert next_step([waiting, owed]) == NOW  # its refund first
        assert find(after(o, {"changes": [waiting]}), "c0") == waiting

    def test_the_order_ends_while_they_are_asked(self):
        """Nobody has to answer any more, what is owed still is, and what was not there does not go back to the count."""
        o = cooking()
        waiting, owed = change(o, 0, 1), change(o, 1, state="removed", answered_at=NOW, refund_kobo=100)
        o = after(o, {"changes": [waiting, owed]})
        fields = called_off_while_asking(o, NOW, {waiting.item_id: 2, "Pepper": 1})
        assert [c.state for c in fields["changes"]] == ["withdrawn", "removed"]
        assert fields["change_due_at"] == NOW
        assert fields["stock_taken"] == {waiting.item_id: 1, "Pepper": 1}
        assert "stock_taken" not in called_off_while_asking(o, NOW, None)

    def test_what_is_refunded_later_is_what_the_order_costs_now(self):
        """Called off after something came off it: the customer gets all of the smaller order back, on top of the first."""
        o = cooking("food, the shop's")
        first = change(o, 0, 1)
        left = without(o, first)
        assert left is not None
        now = after(o, decided(o, first, left, replaced=False, by="rule", now=NOW))
        plan = propose(now, "shop_cannot_fulfil", PricingConfig().refunds)
        assert plan.amount_kobo + left.refund_kobo == o.breakdown.total_kobo


class TestAllergies:
    """The apps write them on one line of the order only, and the kitchen must read them until the last dish is packed."""

    @staticmethod
    def off(o: Order, at: int = 0, **more) -> list[str | None]:
        left = without(o, change(o, at, **more), replaced="offer" in more)
        assert left is not None
        return [ln.notes for ln in left.lines]

    def test_another_line_says_it_when_that_one_comes_off(self):
        o = cooking()
        o.lines[0].notes, o.lines[1].notes = "Allergies: peanuts, milk · less pepper", "very cold"
        assert self.off(o) == ["Allergies: peanuts, milk · very cold"]
        o.lines[1].notes = None
        assert self.off(o) == ["Allergies: peanuts, milk"]
        o.lines[1].notes = "Allergies: peanuts, milk"
        assert self.off(o) == ["Allergies: peanuts, milk"]  # said once is enough

    def test_a_line_that_stays_keeps_its_note(self):
        o = cooking()
        o.lines[0].notes = "Allergies: peanuts"
        assert self.off(o, quantity=1) == ["Allergies: peanuts", None]
        assert self.off(o, at=1) == ["Allergies: peanuts"]
        instead = line("Fried rice", 600000).model_copy(update={"notes": "Allergies: peanuts"})
        assert self.off(o, offer=instead) == ["Allergies: peanuts", None]

    def test_what_is_cut_for_want_of_room_is_not_the_allergy(self):
        o = cooking()
        o.lines[0].notes, o.lines[1].notes = "Allergies: peanuts", "x" * 200
        [note] = self.off(o)
        assert note.startswith("Allergies: peanuts · xxx") and len(note) == 200
        # Said at the end of a long note in words of their own.
        long = "x" * 172 + "and I am allergic to peanuts"
        o.lines[0].notes, o.lines[1].notes = long, "very cold"
        assert self.off(o) == [long]

    def test_what_comes_instead_says_what_the_line_says_now(self):
        """The shop's offer is as old as its question. Since then an allergy can have moved here."""
        o = cooking()
        o.lines[1].notes = "Allergies: peanuts"
        assert self.off(o, at=1, offer=line("Malt drink", 60000)) == [None, "Allergies: peanuts"]

    def test_a_friend_does_not_get_what_somebody_else_is_allergic_to(self):
        o = cooking()
        o.lines[0].notes = "Allergies: peanuts"
        o.lines[0].member_uid, o.lines[1].member_uid = "ada", "bayo"
        assert self.off(o) == [None]


class TestWhoMay:
    @pytest.mark.parametrize("status", list(S))
    def test_only_while_the_shop_works_on_it(self, status):
        cooks = status in (S.RESTAURANT_ACCEPTED, S.PREPARING, S.RIDER_ASSIGNED)
        o = cooking(status=status)
        assert may_change_items(o) is cooks
        assert shop_actions(o)["change_items"] is cooks
        assert not may_change_items(cooking(status=status, ready_at=NOW))

    @pytest.mark.parametrize("status", [S.RESTAURANT_ACCEPTED, S.PREPARING, S.RIDER_ASSIGNED])
    def test_nothing_is_ready_while_the_customer_decides(self, status):
        o = cooking(status=status)
        waits = after(o, {"changes": [change(o, 0)]})
        assert shop_actions(o)["ready"] and not shop_actions(waits)["ready"]
        assert shop_actions(waits)["cannot_fulfil"] and shop_actions(waits)["change_items"]
        moves = {m.to for m in staff_moves(waits)}
        assert not moves & {S.READY_FOR_PICKUP, S.PICKED_UP} and S.REFUND_PENDING in moves
        assert S.READY_FOR_PICKUP in {m.to for m in staff_moves(o)}
