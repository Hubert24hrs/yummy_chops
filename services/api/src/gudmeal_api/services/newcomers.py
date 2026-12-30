"""Is somebody new here, and may they (still) use this voucher? Whoever signs out, or opens a private window, is a new guest
(ADR-0032), so their account alone does not say it: the phone number they order with says it too. Numbers are typed in and not
confirmed, so this ends the easy way; somebody who makes up another number for every order still counts as new (ADR-0016)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from ..domain.models import Order, OrderStatus, Voucher
from ..domain.people import phone_forms
from ..errors import VoucherInvalid
from ..repositories import Repositories

#: How the codes begin that people get for a friend's invitation.
GIFT = "YCR-"
UNPAID = (OrderStatus.DRAFT, OrderStatus.PENDING_PAYMENT)
CALLED_OFF = (OrderStatus.CANCELLED, OrderStatus.REFUND_PENDING, OrderStatus.REFUNDED)


async def of_others(repos: Repositories, uid: str, numbers: Iterable[str | None]) -> list[Order]:
    """Orders that other accounts made with one of these phone numbers. One that was called off before anybody had it doesn't
    count, and has given its voucher back."""
    forms = list(dict.fromkeys(form for number in numbers for form in phone_forms(number or "")))
    if not forms:
        return []
    found = await repos.orders.find(where=[("customer_phone", "in", forms)], limit=500)
    return [
        o
        for o in found
        if o.customer_id != uid and not o.is_leg and (o.completed_at or o.status not in CALLED_OFF)
    ]


async def known_number(
    repos: Repositories, uid: str, numbers: Iterable[str | None], *, before: datetime | None = None
) -> bool:
    """Somebody has ordered with one of these numbers under another account (`before` this moment)."""
    return any(
        o.status not in UNPAID and (before is None or o.created_at < before)
        for o in await of_others(repos, uid, numbers)
    )


def counts_once(voucher: Voucher) -> bool:
    """What people earned themselves, by points or by inviting somebody, is theirs. The rest is for one person once, whatever
    account they order with."""
    return voucher.customer_id is None or voucher.source == "referral"


async def ensure_theirs(
    repos: Repositories, voucher: Voucher, uid: str, numbers: Iterable[str | None], *, used: int
) -> None:
    """Refuses a voucher that whoever has one of these numbers may not use (any more). `used`: how often this account did."""
    others = await of_others(repos, uid, numbers)
    codes = [o.breakdown.voucher_code or "" for o in others]
    if voucher.source == "referral":
        # An order that is not paid yet makes nobody a customer. One with such a gift on it does: else they pay for many at once.
        if any(
            o.status not in UNPAID or code.startswith(GIFT) for o, code in zip(others, codes, strict=True)
        ):
            raise VoucherInvalid(
                "This gift is for new customers, and somebody has ordered with this phone number before. "
                "Take it off to go on."
            )
    elif used + codes.count(voucher.code) >= voucher.per_customer_limit:
        raise VoucherInvalid("This voucher was used with this phone number already. Take it off to go on.")
