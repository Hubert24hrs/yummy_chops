"""Why a rider says no to a job, gives one back or needs help with one (ADR-0040). The rider app offers the same codes;
the words here are for the team, and for what the rider, the customer and the shop are told."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, get_args

DeclineCode = Literal["too_far", "busy", "low_pay", "bike_problem", "other"]
HandBackCode = Literal[
    "bike_problem", "accident", "too_far", "shop_too_slow", "shop_closed", "personal", "other"
]
ReportKind = Literal[
    "shop_not_ready", "shop_closed", "customer_unreachable", "wrong_address", "customer_refused", "other"
]

REASONS: dict[str, str] = {
    "too_far": "Too far away",
    "busy": "Busy with something else",
    "low_pay": "The pay is too low",
    "bike_problem": "A problem with the bike",
    "accident": "An accident",
    "shop_too_slow": "The shop takes too long",
    "shop_closed": "The shop is closed",
    "personal": "A personal reason",
    "other": "Something else",
}


def in_words(code: str | None, text: str | None) -> str | None:
    """What the team reads: the reason that was chosen, and what the rider wrote next to it."""
    said = " ".join((text or "").split())
    chosen = REASONS.get(code or "")
    if chosen and said and code != "other":
        return f"{chosen}: {said}"[:300]
    return (said or chosen or "")[:300] or None


@dataclass(frozen=True)
class Report:
    title: str  # what the team sees
    next_step: str  # what the rider is told to do
    customer: tuple[str, str] | None = None  # title and text of the notice they get, if any
    shop: tuple[str, str] | None = None


REPORTS: dict[ReportKind, Report] = {
    "shop_not_ready": Report(
        "A rider is waiting at the shop",
        "We told the shop that you are waiting. Our team can see it too. If it takes too long you can give the job back.",
        shop=("Your rider is waiting", "{rider} is waiting for order {code}. Please get it ready now."),
    ),
    "shop_closed": Report(
        "A rider found the shop closed",
        "Please wait a few minutes: our team can see it and will call the shop. If nobody answers, give the job back.",
    ),
    "customer_unreachable": Report(
        "A rider can't reach the customer",
        "We sent the customer a message. Call them again and wait at least 10 minutes. Our team can see it too. "
        "Never leave the order without the customer's code.",
        customer=(
            "Your rider is outside",
            "{rider} is outside with your order and can't reach you. Please answer your phone.",
        ),
    ),
    "wrong_address": Report(
        "A rider can't find the address",
        "We asked the customer to help you find it. Call them if you can. Our team can see it too.",
        customer=(
            "Your rider can't find you",
            "{rider} can't find your address. Please answer your phone, or correct the delivery instructions of "
            "your order.",
        ),
    ),
    "customer_refused": Report(
        "A customer refuses an order",
        "Keep the order with you for now. Our team can see it and will tell you what to do with it.",
    ),
    "other": Report(
        "A rider needs help with an order", "Our team has your message and will get back to you."
    ),
}

#: The same before the rider has the order: nobody is at the customer's door yet.
BEFORE_PICKUP: dict[ReportKind, Report] = {
    "customer_unreachable": Report(
        "A rider can't reach the customer",
        "We asked the customer to answer their phone. Try again in some minutes. Our team can see it too.",
        customer=(
            "Your rider is trying to call you",
            "{rider} can't reach you about order {code}. Please answer your phone.",
        ),
    ),
}


def words_for(kind: ReportKind, *, collected: bool) -> Report:
    return REPORTS[kind] if collected else BEFORE_PICKUP.get(kind, REPORTS[kind])


DECLINE_CODES: tuple[str, ...] = get_args(DeclineCode)
HAND_BACK_CODES: tuple[str, ...] = get_args(HandBackCode)
REPORT_KINDS: tuple[str, ...] = get_args(ReportKind)
assert set(REASONS) >= {*DECLINE_CODES, *HAND_BACK_CODES} and set(REPORTS) == set(REPORT_KINDS)
