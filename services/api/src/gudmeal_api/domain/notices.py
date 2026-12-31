"""Notices: what the platform tells people on their phones, and how (docs/adr/0037-phone-notices.md).

Each kind says which app shows it, how it sounds, how long it is worth delivering and which older notice it replaces.
The apps know the same kinds and channels (mobile/core/lib/src/notices.dart); tests/unit/test_notices.py compares the
two sides."""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from textwrap import shorten


class PhoneApp(StrEnum):
    CUSTOMER = "customer"
    RIDER = "rider"
    SHOP = "shop"  # not on a phone: the shops' website, in a browser that was allowed to show notices


class Notice(StrEnum):
    """What a notice is about. The app opens the page that belongs to it."""

    ORDER = "order"  # news about a customer's order
    GROUP_ORDER = "group_order"
    PLUS = "plus"
    REWARDS = "rewards"
    SUPPORT = "support"  # an answer to a support request
    APPLICATION = "application"  # to ride or to sell on Yummy Chops
    BUSINESS = "business"  # to the owner of a business, about its bank account
    JOB_OFFER = "job_offer"  # a delivery offered to a rider, for some seconds
    JOB = "job"  # news about a delivery the rider has
    RIDER_BANK = "rider_bank"
    RIDER_PAYOUT = "rider_payout"
    RIDER_KYC = "rider_kyc"
    SHOP = "shop"  # to everybody who works in a shop: a new order, one that was called off, a complaint


class Way(StrEnum):
    """How news gets to somebody, besides the list in their account."""

    APP = "app"
    EMAIL = "email"
    SMS = "sms"  # costs money for each one: only what cannot wait, to people without the app
    WHATSAPP = "whatsapp"  # only for those who asked for it


#: What people can switch off without missing anything about an order, their money or an answer.
CAN_BE_QUIET = frozenset({Notice.PLUS, Notice.REWARDS})


# A phone keeps the sound and importance a channel was first made with, so a change needs a new name (`…_v2`).
ORDERS_CHANNEL = "orders_v1"  # customer app
JOBS_CHANNEL = "jobs_v1"  # rider app: new jobs, with their own ring
DELIVERIES_CHANNEL = "deliveries_v1"  # rider app
ACCOUNT_CHANNEL = "account_v1"  # both apps
JOB_SOUND = "new_job"  # res/raw/new_job in the rider app


@dataclass(frozen=True)
class NoticeRule:
    apps: tuple[PhoneApp, ...]
    channel: str
    #: How long a phone without a connection may still be told. Without a limit Google keeps trying for four weeks, and
    #: by then somebody else may be signed in on that phone.
    lifetime: timedelta
    #: Wakes a sleeping phone. For news people wait for; Google slows down apps that use it for anything else.
    urgent: bool = False
    #: A newer notice with the same tag takes the older one's place on the phone.
    tag: str | None = None
    #: Android 7 only; from Android 8 on the channel decides.
    sound: str = "default"
    #: The other ways it goes out by, where they are set up (services/channels.py). Some news adds more.
    also: frozenset[Way] = frozenset()


_CUSTOMER = (PhoneApp.CUSTOMER,)
_RIDER = (PhoneApp.RIDER,)
_BOTH = (PhoneApp.CUSTOMER, PhoneApp.RIDER)
_NEWS = timedelta(hours=2)
_DAY = timedelta(days=1)
_WHATSAPP = frozenset({Way.WHATSAPP})

RULES: dict[Notice, NoticeRule] = {
    Notice.ORDER: NoticeRule(
        _CUSTOMER, ORDERS_CHANNEL, _NEWS, urgent=True, tag="order-{order_id}", also=_WHATSAPP
    ),
    Notice.GROUP_ORDER: NoticeRule(
        _CUSTOMER, ORDERS_CHANNEL, _NEWS, urgent=True, tag="group-{group_order_id}", also=_WHATSAPP
    ),
    Notice.PLUS: NoticeRule(_CUSTOMER, ACCOUNT_CHANNEL, _DAY),
    Notice.REWARDS: NoticeRule(_CUSTOMER, ACCOUNT_CHANNEL, _DAY),
    Notice.SUPPORT: NoticeRule(
        _BOTH,
        ACCOUNT_CHANNEL,
        _DAY,
        urgent=True,
        tag="ticket-{ticket_id}",
        also=frozenset({Way.EMAIL, Way.WHATSAPP}),
    ),
    Notice.APPLICATION: NoticeRule(_BOTH, ACCOUNT_CHANNEL, _DAY),
    # Also on the shops' site and by e-mail: an owner may use nothing else, and it can be somebody else who changed it.
    Notice.BUSINESS: NoticeRule(
        tuple(PhoneApp), ACCOUNT_CHANNEL, _DAY, urgent=True, also=frozenset({Way.EMAIL})
    ),
    # An offer lasts seconds (its own `expires_at`); the lifetime here is only the most it could ever be.
    Notice.JOB_OFFER: NoticeRule(
        _RIDER, JOBS_CHANNEL, timedelta(minutes=5), urgent=True, tag="offer", sound=JOB_SOUND
    ),
    Notice.JOB: NoticeRule(_RIDER, DELIVERIES_CHANNEL, _NEWS, urgent=True, tag="job-{order_id}"),
    Notice.RIDER_BANK: NoticeRule(_RIDER, ACCOUNT_CHANNEL, _DAY),
    Notice.RIDER_PAYOUT: NoticeRule(_RIDER, ACCOUNT_CHANNEL, _DAY),
    Notice.RIDER_KYC: NoticeRule(_RIDER, ACCOUNT_CHANNEL, _DAY),
    # Browsers have no channels. The shops' website also rings by itself while it is open.
    Notice.SHOP: NoticeRule((PhoneApp.SHOP,), ACCOUNT_CHANNEL, _NEWS, urgent=True, tag="shop-{order_id}"),
}


def apps_for(kind: Notice, data: Mapping[str, str]) -> tuple[PhoneApp, ...]:
    """Where a notice belongs. Our answer goes to where they asked: the same person can order food, ride for us and have a
    shop."""
    role = data.get("role")
    if kind == Notice.SUPPORT and role in set(PhoneApp):
        return (PhoneApp(role),)
    return RULES[kind].apps


def kinds_in(app: PhoneApp) -> list[Notice]:
    """What the list of an app is made of. Without the offers of a job: they are over after some seconds, and a busy rider
    gets hundreds."""
    return [
        kind
        for kind, rule in RULES.items()
        if kind != Notice.JOB_OFFER and (app in rule.apps or kind == Notice.SUPPORT)
    ]


def page_for(data: Mapping[str, str]) -> str:
    """The page of the customers' website that belongs to a notice."""
    if "ticket_id" in data:
        return "/support"
    if "order_id" in data:
        return f"/orders/{data['order_id']}"
    if "group_order_id" in data:
        return f"/group/{data['group_order_id']}"
    return "/account"


_IN_A_TEXT = str.maketrans(
    {"₦": "N", "×": "x", "’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "·": "-"}
)


def sms_text(title: str, body: str) -> str:
    """At most two text messages long, in letters that do not make them shorter and dearer (no ₦, no accents)."""
    end = "" if title[-1:] in "?!." else "."
    text = unicodedata.normalize("NFKD", f"Yummy Chops: {title}{end} {body}".translate(_IN_A_TEXT))
    return shorten(text.encode("ascii", "ignore").decode(), 306, placeholder="...")


def tag_for(kind: Notice, data: Mapping[str, str]) -> str | None:
    """The tag of a notice with this data; none when the kind has no tag or the data misses what it is made of."""
    template = RULES[kind].tag
    if template is None:
        return None
    try:
        return template.format_map(data)
    except KeyError:
        return None
