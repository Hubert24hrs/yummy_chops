"""Payment orchestration: gateway checkout (with failover), server-side verification, webhooks, refunds and
settlement postings. Everything is paid on a gateway's page: by card, bank transfer or USSD (ADR-0038)."""

from __future__ import annotations

import logging
import secrets
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal, get_args

from pydantic import StringConstraints
from sqlalchemy import ColumnElement, Select, and_, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from ..domain.growth import GroupShare
from ..domain.models import Order, OrderChange
from ..domain.money import allocate, format_naira
from ..domain.pricing import vat_inclusive_split
from ..domain.refunds import (
    IN_WORDS,
    OTHER_PAYMENT,
    PARTS,
    SMALLER_ORDER,
    SO_FAR,
    Liability,
    Stage,
    Taken,
    left_of,
    long_haul,
    paid_parts,
    reason_label,
    share_of,
    spread,
    stage_of,
    taken_by,
)
from ..errors import (
    NotFound,
    OwnRequest,
    PaymentProviderError,
    ServiceUnavailable,
    StillRunning,
    Unauthenticated,
    ValidationFailed,
)
from ..ledger import ledger as postings
from ..ledger.audit import AuditLog
from ..ledger.db import Database, locked
from ..ledger.ledger import LedgerService
from ..ledger.outbox import OutboxRelay, add_outbox_event
from ..ledger.tables import (
    CommissionRecord,
    FinancialAccount,
    FinancialTransaction,
    LedgerEntry,
    PaymentEvent,
    PaymentRecord,
    RefundRecord,
    new_id,
)
from ..logging_setup import log_event
from ..payments.base import (
    PaymentProvider,
    ProviderOutcomeUnknown,
    RefundResult,
    RefundStatus,
    SplitInstruction,
    WebhookEvent,
    has_none,
    name_of,
)
from ..repositories import Repositories
from ..security.rbac import Permission, Principal, require
from .blocks import Blocks

logger = logging.getLogger(__name__)
REUSE_WINDOW = timedelta(minutes=25)
#: No order is under way for longer. A shop that was paid ahead for an older one owes that money back.
LONGEST_ORDER = timedelta(days=30)
# A checkout nobody finished, or that the gateway never answers for, stops being asked about after this long.
GIVE_UP_AFTER = timedelta(days=1)
# Paystack calls a checkout "abandoned" as long as nobody has paid, and a bank transfer can arrive later.
ASK_AGAIN_AFTER = timedelta(hours=1)
# So these pages can still bring money: only one that was paid, or whose money finance has to look at, is over.
MAY_STILL_BE_PAID = ("initialized", "pending", "abandoned", "failed")
# Refunds that stopped on the way: one that was approved but never sent, and one the provider has not settled.
RESUME_REFUNDS_AFTER = timedelta(minutes=5)
ASK_ABOUT_REFUNDS_AFTER = timedelta(hours=1)
#: A round of the sweep starts no new call after this many seconds: a provider that does not answer takes 15 for each.
REFUNDS_ROUND = 20.0
# Refunds that are with the provider: being made, or waiting for the customer's bank details.
SENT_REFUNDS = ("processing", "needs_attention")
# Refunds that are still owed or on their way. They hold their amount, so it cannot be refunded twice: also one that failed,
# as finance sends it again.
HELD_REFUNDS = ("requested", "approved", *SENT_REFUNDS, "failed")
# Refunds that came to nothing: finance refused it, or the money went back another way before it was sent.
ENDED_REFUNDS = ("rejected", "called_off")
# What finance reads on a refund when the provider says how it stands, and the event that tells the customer.
REFUND_STANDS = {
    "processing": "the payment provider is processing the refund",
    "failed": "the payment provider could not refund it",
    "needs_attention": "the payment provider needs the customer's bank details to send this refund",
}
# How the notes of a refund on its way begin. Once the customer has the money, none of them is true any more.
ON_ITS_WAY = (*REFUND_STANDS.values(), "no answer from the payment provider", "provider error")
REFUND_EVENTS = {"failed": "refund.failed", "needs_attention": "refund.needs_details"}
# The provider's messages about refunds; every other one says that it is working on it.
REFUND_SAYS: dict[str, RefundStatus] = {
    "refund.processed": "processed",
    "refund.failed": "failed",
    "refund.needs_attention": "needs_attention",
}
# Of several attempts at one refund, the one that got furthest says how it stands.
FURTHEST: tuple[RefundStatus, ...] = ("processed", "pending", "needs_attention", "failed")
# What we owe a customer whatever becomes of the order: it was never the order's money, or is not any more.
APART = (*OTHER_PAYMENT, SMALLER_ORDER)
# How a bank ends a dispute when the customer gets the money. "declined" is the other way round.
GIVEN_TO_THE_CUSTOMER = ("merchant-accepted", "auto-accepted")
WENT_BACK = "went back on the payment provider's own pages"
# What our team reads about another refund of the same order.
ANOTHER = ("id", "amount_kobo", "status", "reason_label", "created_at", "things")
# What a payment is for. Money that arrives for anything else is flagged for finance, never guessed at.
Purpose = Literal["order", "basket", "plus", "group_share"]
# The gateway a request asks for. Any word is let in, so that one we do not have gets an answer in plain words
# (`PaymentService.gateways`): apps from before ADR-0038 may still say "wallet" or "cash".
GatewayName = Annotated[str, StringConstraints(max_length=40)]
# Run inside the transaction that records a new checkout, before the record is written (it may refuse).
CheckoutGuard = Callable[[AsyncSession], Awaitable[None]]
# Top-level domains reserved for testing and examples (RFC 2606, RFC 6761): no mailbox exists there.
_UNDELIVERABLE_TLDS = frozenset({"test", "example", "invalid", "localhost", "local"})


def utcnow() -> datetime:
    return datetime.now(UTC)


def _still_open(page: PaymentRecord, provider: str, amount_kobo: int) -> bool:
    """Whether the payer can go on with a page that was opened before."""
    return (
        page.provider == provider
        and bool(page.authorization_url)
        and page.amount_kobo == amount_kobo
        and utcnow() - _aware(page.created_at) < REUSE_WINDOW
    )


def payment_view(rec: PaymentRecord) -> dict[str, Any]:
    return {
        "id": rec.id,
        "order_id": rec.order_id,
        "purpose": rec.purpose,
        "provider": rec.provider,
        "reference": rec.reference,
        "amount_kobo": rec.amount_kobo,
        "currency": rec.currency,
        "status": rec.status,
        "authorization_url": rec.authorization_url,
        "channel": rec.channel,
        "paid_at": rec.paid_at,
        "refunded_kobo": rec.refunded_kobo,
        "received_kobo": rec.received_kobo,
        "created_at": rec.created_at,
        "failure_reason": rec.failure_reason,
    }


def _paid_for(rec: PaymentRecord) -> list[str]:
    """The orders of a payment: one, or those of a mixed cart."""
    return [str(i) for i in (rec.order_id, *(c["order_id"] for c in rec.covers or ())) if i]


@dataclass(frozen=True)
class Arrived:
    """A payment for an order that is on our books."""

    topic: str  # the event that says so
    payload: dict[str, Any]
    kobo: int  # what of it no refund gave back or holds


@dataclass(frozen=True)
class GoneBack:
    """How far the refunds of an order are."""

    amount_kobo: int  # back with whoever paid, from us or from their bank
    to: dict[str, int]  # the same for each of them: friends who share a bill
    in_full: bool
    under_way: int  # refunds that are not over: one that failed is tried again
    ended: int  # refunds that came to nothing: finance refused them, or the money was gone already


@dataclass(frozen=True)
class Standing:
    """How the money of one payment stands with the order that it came for."""

    price: int  # what it pays of the order, as the order is now
    ours: int  # of that, what we gave back or will
    bank: int  # of that, what the customer's bank took
    owed: int  # not for the order and not given back yet: it came twice, was more than was open, or something was sold out

    @property
    def off(self) -> int:
        return min(self.price, self.ours + self.bank)


def refund_view(rec: RefundRecord) -> dict[str, Any]:
    return {
        "id": rec.id,
        "order_id": rec.order_id,
        "payment_id": rec.payment_id,
        "amount_kobo": rec.amount_kobo,
        "reason": rec.reason,
        "reason_code": rec.reason_code,
        "reason_label": IN_WORDS.get(rec.reason_code or ""),  # type: ignore[call-overload]
        "parts": rec.parts,
        "lines": rec.lines or [],
        "shop_kobo": rec.shop_kobo,
        "rider_kobo": rec.rider_kobo,
        "liability": rec.liability,
        "stage": rec.stage,
        "status": rec.status,
        "requested_by": rec.requested_by,
        "requested_by_name": rec.requested_by_name,
        "decided_by": rec.decided_by,
        "decided_by_name": rec.decided_by_name,
        "decision_note": rec.decision_note,
        "ticket_id": rec.ticket_id,
        "provider_note": rec.provider_note,
        "provider_refund_id": rec.provider_refund_id,
        "sent_to": rec.sent_to,
        "sent_at": rec.sent_at,
        "created_at": rec.created_at,
        "decided_at": rec.decided_at,
        "completed_at": rec.completed_at,
    }


def refund_of(rec: RefundRecord, order: Order | None) -> dict[str, Any]:
    """A refund for our team, with the order as people know it: its code, and which things of it the refund is about. Not of
    something that was sold out: it is off the order, and the reason names it."""
    lines = order.lines if order and rec.reason_code not in APART else []
    return {
        **refund_view(rec),
        "reason_label": reason_label(rec.reason_code, order),
        "order_code": order.short_code if order else None,
        "things": [
            {"name": lines[each["line"]].name, "quantity": each["quantity"]}
            for each in rec.lines or []
            if each["line"] < len(lines)
        ],
    }


@dataclass(frozen=True)
class Wanted:
    """A refund as somebody, or an event, asks for it; one record for every payment that it goes back to."""

    order_id: str | None
    reason: str
    liability: Liability
    stage: Stage
    requested_by: str
    requested_by_name: str | None = None
    reason_code: str | None = None
    lines: tuple[Mapping[str, int], ...] = ()
    shop_kobo: int = 0
    rider_kobo: int = 0
    ticket_id: str | None = None


class ProviderHealth:
    """Tiny circuit breaker: after `threshold` consecutive failures a gateway is tried last for `cooldown`."""

    def __init__(self, threshold: int = 3, cooldown: timedelta = timedelta(minutes=2)) -> None:
        self.threshold = threshold
        self.cooldown = cooldown
        self._failures: dict[str, tuple[int, datetime]] = {}

    def record(self, name: str, *, ok: bool) -> None:
        if ok:
            self._failures.pop(name, None)
            return
        count, _ = self._failures.get(name, (0, utcnow()))
        self._failures[name] = (count + 1, utcnow())

    def degraded(self, name: str) -> bool:
        count, last = self._failures.get(name, (0, None))
        return count >= self.threshold and last is not None and utcnow() - last < self.cooldown


class PaymentService:
    def __init__(
        self,
        *,
        db: Database,
        ledger: LedgerService,
        audit: AuditLog,
        relay: OutboxRelay,
        repos: Repositories,
        blocks: Blocks,
        providers: Mapping[str, PaymentProvider],
        default_provider: str,
        callback_url: str | Callable[[], str],
        email_fallback_domain: str,
        refund_auto_approve_limit_kobo: int = 0,
        failover_provider: str | None = None,
        split_exposure_limit_kobo: int = 20_000_000,
    ) -> None:
        self.db = db
        self.ledger = ledger
        self.audit = audit
        self.relay = relay
        self.repos = repos
        self.blocks = blocks
        self.providers = dict(providers)
        self.default_provider = default_provider
        self.failover_provider = failover_provider
        self.callback_url = callback_url
        self.email_fallback_domain = email_fallback_domain
        self.refund_auto_approve_limit = refund_auto_approve_limit_kobo
        self.split_exposure_limit = split_exposure_limit_kobo
        self.health = ProviderHealth()
        #: Whether somebody else on our team may do this too. The container sets it, as the team's list needs this service.
        self.others_who_may: Callable[[str, Permission], Awaitable[bool]] | None = None

    def payer_email(self, principal: Principal) -> str:
        """The email a payment gateway gets for this payer. Gateways require one: customers who signed in without an
        email, and accounts on special-use domains that can never receive mail (the demo accounts' @yummychops.test;
        RFC 2606 and 6761), which Paystack refuses ("email must be a valid email"), get an address on our own domain."""
        email = (principal.email or "").strip()
        domain = email.rpartition("@")[2].lower()
        if "@" not in email or not domain or domain.rsplit(".", 1)[-1] in _UNDELIVERABLE_TLDS:
            return f"{principal.uid}@{self.email_fallback_domain}"
        return email

    def _return_to(self, query: str) -> str:
        """Where the payment page sends the payer back. The address can change while the API runs (phone tests
        follow the laptop's Wi-Fi address), so it is worked out for each payment."""
        base = self.callback_url() if callable(self.callback_url) else self.callback_url
        return f"{base}?{query}"

    def provider(self, name: str | None) -> PaymentProvider:
        key = name or self.default_provider
        provider = self.providers.get(key)
        if provider is None:
            raise ValidationFailed(
                f"Payment provider '{key}' is not configured",
                details={"available": sorted(self.providers)},
            )
        return provider

    def gateways(self, explicit: str | None = None) -> list[str]:
        """Gateways to try, in order: the one asked for, else the default then the backup (healthy first)."""
        if explicit:
            if explicit not in self.providers:
                raise ValidationFailed(
                    "Orders are paid by card, bank transfer or USSD now. Please update the app.",
                    details={"available": sorted(self.providers)},
                )
            return [explicit]
        names = [self.default_provider]
        backup = self.failover_provider
        if backup and backup != self.default_provider and backup in self.providers:
            names.append(backup)
        healthy = [n for n in names if not self.health.degraded(n)]
        return healthy + [n for n in names if n not in healthy]

    # ============================================================================ gateway checkout
    async def initiate(
        self, order: Order, principal: Principal, provider_name: str | None, idempotency_key: str
    ) -> dict[str, Any]:
        names = self.gateways(provider_name)
        async with self.db.session() as s:
            if await self._is_paid(s, [order.id]):
                raise ValidationFailed("This order is already paid")
            existing = await s.scalar(
                select(PaymentRecord)
                .where(PaymentRecord.order_id == order.id, PaymentRecord.status == "pending")
                .order_by(PaymentRecord.created_at.desc())
                .limit(1)
            )
        if existing is not None and _still_open(existing, names[0], order.breakdown.total_kobo):
            return self._init_view(existing)
        return await self._hosted_checkout(
            names,
            split=await self.split_for(order),
            purpose="order",
            order_id=order.id,
            customer_id=order.customer_id,
            amount_kobo=order.breakdown.total_kobo,
            reference_stem=f"YC-{order.short_code}",
            idempotency_key=f"{order.id}:{idempotency_key}",
            principal=principal,
            callback_url=self._return_to(f"order_id={order.id}"),
            metadata={"order_id": order.id, "short_code": order.short_code, "customer_id": order.customer_id},
        )

    async def split_for(self, order: Order) -> SplitInstruction | None:
        """How an order's card payment is split when its business has a bank account at the provider: the business's
        earning goes straight to it, Yummy Chops keeps the rest (fees, commission, delivery). None when there is no
        such account (docs/adr/0028-business-branches-and-split-payments.md).

        A split pays the shop before the order is finished, and a refund then comes out of Yummy Chops' own
        balance. So the money a shop has had ahead of its earnings (its ledger balance below zero: splits of
        unfinished orders, and shares of refunded ones it owes back) is capped, and a shop that owes money back is not
        paid ahead at all: past the limit, or until it is even, the payment is not split and the shop is paid in its
        settlement, which first takes back what it owes."""
        restaurant = await self.repos.restaurants.get(order.restaurant_id) if order.restaurant_id else None
        if restaurant is None or not restaurant.business_id:
            return None
        business = await self.repos.businesses.get(restaurant.business_id)
        if business is None or not business.paystack_subaccount_code:
            return None
        share, total = order.settlement.restaurant_earning_kobo, order.breakdown.total_kobo
        if share <= 0 or share >= total:
            return None
        async with self.db.session() as s:
            account = f"liability:restaurant:{restaurant.id}"
            balance = await self.ledger.balance(s, account)
            owes = await self._owed_back(s, account, balance)
        if owes or balance - share < -self.split_exposure_limit:
            log_event(
                logger,
                "payment not split: the shop owes money back, or is at its limit for money paid ahead",
                restaurant_id=restaurant.id,
                balance_kobo=balance,
                owes_kobo=owes,
                share_kobo=share,
            )
            return None
        return SplitInstruction(subaccount=business.paystack_subaccount_code, platform_kobo=total - share)

    @staticmethod
    async def _owed_back(s: AsyncSession, account: str, balance_kobo: int) -> int:
        """What a shop has to give back: its share of orders that came to nothing, and refunds that it bears. What it was
        paid ahead for orders that are still under way makes its balance negative too, but that is its own."""
        if balance_kobo >= 0:
            return 0
        done = aliased(FinancialTransaction)
        ahead = await s.scalar(
            select(func.coalesce(func.sum(LedgerEntry.amount_kobo), 0))
            .select_from(LedgerEntry)
            .join(FinancialAccount, FinancialAccount.id == LedgerEntry.account_id)
            .join(FinancialTransaction, FinancialTransaction.id == LedgerEntry.transaction_id)
            .join(PaymentRecord, PaymentRecord.reference == FinancialTransaction.reference)
            .where(
                FinancialAccount.code == account,
                LedgerEntry.direction == "debit",
                LedgerEntry.created_at >= utcnow() - LONGEST_ORDER,
                FinancialTransaction.kind == "split_settled",
                PaymentRecord.refunded_kobo < PaymentRecord.amount_kobo,
                ~exists().where(
                    done.order_id == FinancialTransaction.order_id, done.kind == "order_settlement"
                ),
            )
        )
        return max(0, -balance_kobo - int(ahead or 0))

    async def start_plus_checkout(
        self, principal: Principal, amount_kobo: int, provider_name: str | None, idempotency_key: str
    ) -> dict[str, Any]:
        """Hosted checkout for Yummy Chops Plus; the membership starts once the gateway payment is verified."""
        names = self.gateways(provider_name)
        async with self.db.session() as s:
            existing = await s.scalar(
                select(PaymentRecord)
                .where(
                    PaymentRecord.customer_id == principal.uid,
                    PaymentRecord.purpose == "plus",
                    PaymentRecord.status == "pending",
                )
                .order_by(PaymentRecord.created_at.desc())
                .limit(1)
            )
        if existing is not None and _still_open(existing, names[0], amount_kobo):
            return self._init_view(existing)  # a second page could be paid as well
        return await self._hosted_checkout(
            names,
            purpose="plus",
            order_id=None,
            customer_id=principal.uid,
            amount_kobo=amount_kobo,
            reference_stem="YC-PLUS",
            idempotency_key=f"plus:{principal.uid}:{idempotency_key}",
            principal=principal,
            callback_url=self._return_to("purpose=plus"),
            metadata={"purpose": "plus", "customer_id": principal.uid},
        )

    async def start_share_checkout(
        self,
        principal: Principal,
        order: Order,
        amount_kobo: int,
        provider_name: str | None,
        idempotency_key: str,
    ) -> dict[str, Any]:
        """Hosted checkout for one member's share of a group order (or the rest of the bill, for the host)."""
        return await self._hosted_checkout(
            self.gateways(provider_name),
            purpose="group_share",
            order_id=order.id,
            customer_id=principal.uid,
            amount_kobo=amount_kobo,
            reference_stem=f"YC-{order.short_code}-G",
            idempotency_key=share_key(order.id, principal.uid, idempotency_key),
            principal=principal,
            callback_url=self._return_to(f"group_order_id={order.group_order_id}"),
            metadata={
                "purpose": "group_share",
                "order_id": order.id,
                "group_order_id": order.group_order_id,
                "customer_id": principal.uid,
            },
        )

    async def group_share_payments(self, order_id: str) -> list[dict[str, Any]]:
        async with self.db.session() as s:
            rows = (
                await s.scalars(
                    select(PaymentRecord)
                    .where(
                        PaymentRecord.order_id == order_id,
                        PaymentRecord.purpose == "group_share",
                        PaymentRecord.status == "succeeded",
                    )
                    .order_by(PaymentRecord.created_at)
                )
            ).all()
            return [
                {
                    "id": r.id,
                    "customer_id": r.customer_id,
                    "amount_kobo": r.amount_kobo,
                    "refunded_kobo": r.refunded_kobo,
                    "left_kobo": await self._refundable(s, r),  # what no refund gave back or holds
                    "provider": r.provider,
                    "reference": r.reference,
                }
                for r in rows
            ]

    async def shares_paid_by(self, uid: str) -> dict[str, tuple[int, int]]:
        """What somebody paid for orders whose bill friends split, by order, and how much of it went back."""
        async with self.db.session() as s:
            rows = await s.execute(
                select(
                    PaymentRecord.order_id,
                    func.sum(PaymentRecord.amount_kobo),
                    func.sum(PaymentRecord.refunded_kobo),
                )
                .where(
                    PaymentRecord.customer_id == uid,
                    PaymentRecord.purpose == "group_share",
                    PaymentRecord.status == "succeeded",
                )
                .group_by(PaymentRecord.order_id)
            )
            return {order_id: (int(paid), int(back)) for order_id, paid, back in rows}

    async def _shares(self, order: Order) -> list[GroupShare]:
        """Which payment settled which share, when friends split the bill."""
        group = await self.repos.group_orders.get(order.group_order_id) if order.group_order_id else None
        return [share for share in group.shares if share.payment_reference] if group else []

    @staticmethod
    async def _refunds_of(
        s: AsyncSession, payments: Sequence[PaymentRecord]
    ) -> dict[str, list[RefundRecord]]:
        """Every refund of each of these payments, also the ones that came to nothing."""
        rows: dict[str, list[RefundRecord]] = {p.id: [] for p in payments}
        for rec in await s.scalars(
            select(RefundRecord)
            .where(RefundRecord.payment_id.in_(list(rows)))
            .order_by(RefundRecord.created_at, RefundRecord.id)
        ):
            rows[rec.payment_id].append(rec)
        return rows

    async def _room(self, s: AsyncSession, order: Order, payments: Sequence[PaymentRecord]) -> dict[str, int]:
        """What a refund of the order can still take from each of these payments: what the order is paid with, less what went
        back of that or is held. What has to go back as something was sold out is kept for its own refund."""
        shares, rows = await self._shares(order), await self._refunds_of(s, payments)
        room = {}
        for p in payments:
            stands = _standing(p, order, shares, rows[p.id])
            room[p.id] = max(0, min(stands.price - stands.off, await self._refundable(s, p)))
        return room

    async def _hosted_checkout(
        self,
        names: list[str],
        *,
        purpose: Purpose,
        order_id: str | None,
        customer_id: str,
        amount_kobo: int,
        reference_stem: str,
        idempotency_key: str,
        principal: Principal,
        callback_url: str,
        metadata: dict[str, Any],
        split: SplitInstruction | None = None,
        guard: CheckoutGuard | None = None,
        covers: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Start a gateway checkout, failing over to the next gateway when one cannot start it. A `split` is used only
        by gateways that can split (the backup gateway takes the whole payment; the business is paid out later).
        A `guard` runs in the transaction that records the checkout and may refuse it."""
        await self.blocks.ensure_may_order(customer_id, phones=[principal.phone], emails=[principal.email])
        email = self.payer_email(principal)
        last_error: PaymentProviderError | None = None
        for attempt, name in enumerate(names):
            provider = self.provider(name)
            now = utcnow()
            key = idempotency_key if attempt == 0 else f"{idempotency_key}:{provider.name}"
            use_split = split if split is not None and getattr(provider, "supports_split", False) else None
            async with self.db.transaction() as s:
                prior = await s.scalar(select(PaymentRecord).where(PaymentRecord.idempotency_key == key))
                if prior is not None and prior.status == "pending" and prior.authorization_url:
                    return self._init_view(prior)  # same request retried
                if prior is not None:  # an earlier attempt failed: this retry gets its own record
                    key = f"{key}:{secrets.token_hex(3)}"
                if guard is not None:
                    await guard(s)
                rec = PaymentRecord(
                    id=new_id(),
                    order_id=order_id,
                    customer_id=customer_id,
                    purpose=purpose,
                    provider=provider.name,
                    reference=f"{reference_stem}-{secrets.token_hex(4).upper()}",
                    amount_kobo=amount_kobo,
                    currency="NGN",
                    status="initialized",
                    idempotency_key=key,
                    split_subaccount=use_split.subaccount if use_split else None,
                    split_amount_kobo=amount_kobo - use_split.platform_kobo if use_split else 0,
                    covers=covers,
                    created_at=now,
                    updated_at=now,
                )
                s.add(rec)
            try:
                init = await provider.initialize(
                    reference=rec.reference,
                    amount_kobo=amount_kobo,
                    email=email,
                    currency="NGN",
                    callback_url=callback_url,
                    metadata=metadata,
                    customer_name=principal.name,
                    customer_phone=principal.phone,
                    split=use_split,
                )
            except PaymentProviderError as exc:
                self.health.record(provider.name, ok=False)
                async with self.db.transaction() as s:
                    row = await s.get(PaymentRecord, rec.id)
                    if row is not None:
                        row.status = "failed"
                        row.failure_reason = exc.message[:500]
                        row.updated_at = utcnow()
                last_error = exc
                if attempt + 1 < len(names):
                    log_event(
                        logger,
                        "payment gateway failover",
                        logging.WARNING,
                        failed=provider.name,
                        next=names[attempt + 1],
                        reference=rec.reference,
                    )
                continue
            self.health.record(provider.name, ok=True)
            async with self.db.transaction() as s:
                row = await s.get(PaymentRecord, rec.id)
                assert row is not None
                row.status = "pending"
                row.authorization_url = init.authorization_url
                row.access_code = init.access_code
                row.updated_at = utcnow()
                view = self._init_view(row)
            if attempt:
                view["failover_from"] = names[0]
            return view
        assert last_error is not None
        raise last_error

    @staticmethod
    def _init_view(rec: PaymentRecord) -> dict[str, Any]:
        return {
            "provider": rec.provider,
            "reference": rec.reference,
            "authorization_url": rec.authorization_url,
            "access_code": rec.access_code,
            "amount_kobo": rec.amount_kobo,
            "currency": rec.currency,
            "payment_status": rec.status,
        }

    # ============================================================================ mixed cart (ADR-0030)
    @staticmethod
    def _covers(orders: list[Order]) -> list[dict[str, Any]]:
        return [
            {"order_id": o.id, "short_code": o.short_code, "amount_kobo": o.breakdown.total_kobo}
            for o in orders
        ]

    @staticmethod
    async def _is_paid(s: AsyncSession, order_ids: list[str]) -> bool:
        """Whether we have a payment for one of these orders, and keep it. One that goes back, as another amount arrived
        than was asked for, does not count from the moment that this is decided: the customer can pay again at once."""
        goes_back = (
            select(func.coalesce(func.sum(RefundRecord.amount_kobo), 0))
            .where(
                RefundRecord.payment_id == PaymentRecord.id,
                RefundRecord.status.in_(HELD_REFUNDS),
            )
            .scalar_subquery()
        )
        kept = await s.scalar(
            select(func.count())
            .select_from(PaymentRecord)
            .where(
                PaymentRecord.order_id.in_(order_ids),
                PaymentRecord.status == "succeeded",
                PaymentRecord.amount_kobo - PaymentRecord.refunded_kobo > goes_back,
            )
        )
        return bool(kept)

    async def initiate_basket(
        self, orders: list[Order], principal: Principal, provider_name: str | None, idempotency_key: str
    ) -> dict[str, Any]:
        """One gateway checkout for several orders of one customer (a mixed cart: one order per shop). Not split:
        each shop is paid in its settlement. When the payment succeeds every order gets its own share of it."""
        ids = [o.id for o in orders]

        async def none_paid(s: AsyncSession) -> None:
            if await self._is_paid(s, ids):
                raise ValidationFailed("One of these orders is already paid")

        covers = self._covers(orders)
        return await self._hosted_checkout(
            self.gateways(provider_name),
            purpose="basket",
            order_id=None,
            customer_id=principal.uid,
            amount_kobo=sum(c["amount_kobo"] for c in covers),
            reference_stem=f"YC-{orders[0].short_code}-B",
            idempotency_key=f"basket:{principal.uid}:{idempotency_key}",
            principal=principal,
            callback_url=self._return_to(f"order_id={ids[0]}"),
            metadata={"purpose": "basket", "order_ids": ids, "customer_id": principal.uid},
            guard=none_paid,
            covers=covers,
        )

    async def _pay_basket_shares(self, s: AsyncSession, basket: PaymentRecord, *, source: str) -> None:
        """A basket payment succeeded: each order it covers gets its own succeeded payment (its share), with the
        money recorded against that order, and is told it is paid, exactly as if it had been paid on its own.
        Refunds, settlement and the receipt then work per order; the shares add up to the basket."""
        paid_at = basket.paid_at or utcnow()
        for n, cover in enumerate(basket.covers or [], start=1):
            amount = int(cover["amount_kobo"])
            share = PaymentRecord(
                id=new_id(),
                order_id=str(cover["order_id"]),
                customer_id=basket.customer_id,
                purpose="order",
                provider=basket.provider,
                reference=f"{basket.reference}-{n}",
                amount_kobo=amount,
                currency=basket.currency,
                status="succeeded",
                channel=basket.channel,
                provider_transaction_id=basket.provider_transaction_id,
                paid_at=paid_at,
                idempotency_key=f"basket-share:{basket.id}:{cover['order_id']}",
                parent_id=basket.id,
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            s.add(share)
            await s.flush()
            short = cover.get("short_code") or share.order_id
            await self.ledger.post(
                s,
                kind="payment_captured",
                idempotency_key=f"payment:{share.id}:captured",
                postings=postings.payment_captured(basket.provider, amount),
                created_by=f"payments:{source}",
                reference=share.reference,
                order_id=share.order_id,
                description=f"Paid for order {short} (one payment for several orders)",
            )
            add_outbox_event(s, *_paid_news(share))

    # ============================================================================ verification
    async def get_payment(self, reference: str) -> PaymentRecord:
        async with self.db.session() as s:
            rec = await s.scalar(select(PaymentRecord).where(PaymentRecord.reference == reference))
        if rec is None:
            raise NotFound("Payment not found")
        return rec

    async def verify_for_customer(self, principal: Principal, reference: str) -> dict[str, Any]:
        rec = await self.get_payment(reference)
        if rec.customer_id != principal.uid and not principal.can(Permission.PAYMENTS_READ):
            raise NotFound("Payment not found")
        return await self.verify_reference(reference, source="client")

    async def verify_reference(
        self, reference: str, *, source: Literal["webhook", "client", "reconcile"]
    ) -> dict[str, Any]:
        rec = await self.get_payment(reference)
        if rec.status == "succeeded":
            return payment_view(rec)
        provider = self.provider(rec.provider)
        result = await provider.verify(reference)
        now = utcnow()
        async with self.db.transaction() as s:
            row = await s.scalar(
                select(PaymentRecord).where(PaymentRecord.reference == reference).with_for_update()
            )
            assert row is not None
            if row.status == "succeeded":
                return payment_view(row)
            s.add(
                PaymentEvent(
                    payment_id=row.id,
                    provider=row.provider,
                    dedupe_key=f"verify:{new_id()}",
                    event_type=f"verify.{result.status}",
                    source=source,
                    payload=result.raw,
                )
            )
            if result.status == "success":
                problems = []
                if result.reference and result.reference != row.reference:
                    problems.append("reference_mismatch")
                if result.amount_kobo != row.amount_kobo:
                    problems.append("amount_mismatch")
                if result.currency != row.currency:
                    problems.append("currency_mismatch")
                if row.purpose not in get_args(Purpose):
                    problems.append("unknown_purpose")
                if problems:
                    row.status = "flagged"
                    row.received_kobo = result.amount_kobo
                    row.provider_transaction_id = result.provider_transaction_id  # it goes back by that
                    row.failure_reason = ",".join(problems)
                    row.updated_at = now
                    AuditLog.add(
                        s,
                        actor_id="system",
                        actor_roles=["system"],
                        action="payment.flagged",
                        resource_type="payment",
                        resource_id=row.id,
                        details={"problems": problems, "reported_amount_kobo": result.amount_kobo},
                    )
                    log_event(
                        logger, "payment flagged", logging.ERROR, reference=reference, problems=problems
                    )
                else:
                    row.paid_at = result.paid_at or now
                    row.provider_transaction_id = result.provider_transaction_id
                    row.channel = result.channel
                    await self._captured(s, row, source=source)
            elif result.status in ("failed", "abandoned", "reversed"):
                row.status = "abandoned" if result.status == "abandoned" else "failed"
                row.failure_reason = (result.gateway_message or result.status)[:500]
                row.updated_at = now
            view = payment_view(row)
        await self.relay.relay_pending()
        return view

    async def _captured(self, s: AsyncSession, row: PaymentRecord, *, source: str) -> None:
        """The money is here: it goes on the books, and what it was for is told that it is paid."""
        now = utcnow()
        row.status = "succeeded"
        row.updated_at = now
        if row.purpose == "group_share":
            await self.ledger.post(
                s,
                kind="payment_captured",
                idempotency_key=f"payment:{row.id}:captured",
                postings=postings.payment_captured(row.provider, row.amount_kobo),
                created_by=f"payments:{source}",
                reference=row.reference,
                order_id=row.order_id,
                description=f"Group order share {row.reference} captured",
            )
            add_outbox_event(s, *_paid_news(row))
        elif row.purpose == "basket":
            await self._pay_basket_shares(s, row, source=source)
        elif row.purpose == "plus":
            cfg = await self.repos.get_pricing_config()
            _, vat = vat_inclusive_split(row.amount_kobo, cfg.vat_bps)
            await self.ledger.post(
                s,
                kind="plus_payment",
                idempotency_key=f"payment:{row.id}:captured",
                postings=postings.plus_paid(row.provider, row.amount_kobo, vat),
                created_by=f"payments:{source}",
                reference=row.reference,
                description="Yummy Chops Plus",
            )
            add_outbox_event(
                s,
                "plus.paid",
                {
                    "customer_id": row.customer_id,
                    "payment_id": row.id,
                    "provider": row.provider,
                    "reference": row.reference,
                    "amount_kobo": row.amount_kobo,
                    "paid_at": (row.paid_at or now).isoformat(),
                },
            )
        else:
            await self.ledger.post(
                s,
                kind="payment_captured",
                idempotency_key=f"payment:{row.id}:captured",
                postings=postings.payment_captured(row.provider, row.amount_kobo),
                created_by=f"payments:{source}",
                reference=row.reference,
                order_id=row.order_id,
                description=f"Payment {row.reference} captured",
            )
            await self._split_settled(s, row, source=source)
            add_outbox_event(s, *_paid_news(row))

    async def _split_settled(self, s: AsyncSession, row: PaymentRecord, *, source: str) -> None:
        """The business's share of a split payment went straight to its bank account: it is paid that much already."""
        if not (row.split_amount_kobo and row.order_id):
            return
        order = await self.repos.orders.get(row.order_id)
        if order is not None and order.restaurant_id:
            await self.ledger.post(
                s,
                kind="split_settled",
                idempotency_key=f"payment:{row.id}:split",
                postings=postings.split_settled(row.provider, order.restaurant_id, row.split_amount_kobo),
                created_by=f"payments:{source}",
                reference=row.reference,
                order_id=row.order_id,
                description=f"Payment {row.reference}: the business's share paid by split",
            )

    async def arrived_for(self, order: Order) -> list[Arrived]:
        """What was paid for an order that still looks unpaid. The provider is asked about every page that was opened for it:
        the customer may have paid on an earlier one, and a message can get lost, or come a moment after our timer. A payment
        that goes back already is not among them. When nothing is found and a provider gave no answer, that is an error."""
        async with self.db.session() as s:
            pages = await s.execute(
                select(PaymentRecord.reference, PaymentRecord.covers)
                .where(
                    or_(
                        PaymentRecord.order_id == order.id,
                        and_(
                            PaymentRecord.customer_id == order.customer_id, PaymentRecord.purpose == "basket"
                        ),
                    ),
                    PaymentRecord.status.in_(MAY_STILL_BE_PAID),
                    PaymentRecord.authorization_url.is_not(None),  # else nobody ever saw the page
                )
                .order_by(PaymentRecord.created_at.desc())
            )
            asked = [ref for ref, covers in pages if covers is None or order.id in _covered(covers)]
        no_answer: Exception | None = None
        for reference in asked:
            try:
                await self.verify_reference(reference, source="reconcile")
            except Exception as exc:
                if not (isinstance(exc, PaymentProviderError) and has_none(exc)):  # nobody has used that page
                    no_answer = exc
        async with self.db.session() as s:
            rows = await s.scalars(
                select(PaymentRecord)
                .where(PaymentRecord.order_id == order.id, PaymentRecord.status == "succeeded")
                .order_by(PaymentRecord.created_at)
            )
            arrived = [Arrived(*_paid_news(row), kobo=await self._refundable(s, row)) for row in rows]
        arrived = [each for each in arrived if each.kobo > 0]
        if no_answer is not None and not arrived:
            raise no_answer
        return arrived

    async def handle_webhook(
        self, provider_name: str, raw_body: bytes, headers: Mapping[str, str], client_ip: str | None
    ) -> dict[str, str]:
        provider = self.providers.get(provider_name)
        if provider is None:
            raise NotFound("Unknown payment provider")
        if not provider.verify_webhook(raw_body, headers, client_ip):
            log_event(
                logger, "webhook signature rejected", logging.WARNING, provider=provider_name, ip=client_ip
            )
            raise Unauthenticated("Invalid webhook signature")
        event = provider.parse_webhook(raw_body)
        async with self.db.session() as s:
            seen = await s.scalar(
                select(PaymentEvent.id).where(
                    PaymentEvent.provider == provider.name, PaymentEvent.dedupe_key == event.dedupe_key
                )
            )
        if seen:
            if event.event_type.startswith("refund."):
                await self._apply_refund_webhook(provider.name, event.event_type, event.data, again=True)
            return {"status": "duplicate"}

        payment_id = None
        if event.event_type in ("charge.success", "charge.failed") and event.reference:
            try:
                await self.verify_reference(event.reference, source="webhook")
                if event.event_type == "charge.success":
                    await self._paid_again(provider, event)
            except NotFound:
                log_event(logger, "webhook for unknown reference", logging.WARNING, reference=event.reference)
        elif event.event_type.startswith("refund."):
            await self._apply_refund_webhook(provider.name, event.event_type, event.data)
        elif event.event_type.startswith("dispute.") and event.reference:
            payment_id = await self._apply_dispute(event)

        # Paystack tells us of much that is none of our business. Of the others we don't know what else they say.
        unread = event.event_type == "other" and not provider.supports_lists
        try:
            async with self.db.transaction() as s:
                s.add(
                    PaymentEvent(
                        payment_id=payment_id,
                        provider=provider.name,
                        dedupe_key=event.dedupe_key,
                        event_type=event.raw_event,
                        source="webhook",
                        payload=event.data,
                    )
                )
                if unread:
                    news = {"provider": provider.name, "event": event.raw_event, "reference": event.reference}
                    add_outbox_event(s, "payment.unread", {**news, "key": event.dedupe_key})
        except IntegrityError:
            return {"status": "duplicate"}
        if unread:
            await self.relay.relay_pending()
        return {"status": "processed"}

    async def _paid_again(self, provider: PaymentProvider, event: WebhookEvent) -> None:
        """One page brought money twice, where the provider lets a reference be paid again. Our books have the first one:
        the team gives the other one back on the provider's pages."""
        number = str(event.data.get("id") or "")
        rec = await self.get_payment(str(event.reference))
        known = rec.provider_transaction_id
        if not number or rec.status != "succeeded" or known in (None, number):
            return
        async with self.db.transaction() as s:
            add_outbox_event(
                s,
                "payment.again",
                {"provider": provider.name, "reference": rec.reference, "number": number, "known": known},
            )
        await self.relay.relay_pending()

    async def reconcile_stale(
        self, older_than: timedelta = timedelta(minutes=10), limit: int = 100
    ) -> dict[str, int]:
        """`unanswered`: those we asked about a second time and heard nothing. Once can be a bad connection."""
        now = utcnow()
        cutoff = now - older_than
        columns = select(PaymentRecord.reference, PaymentRecord.created_at)
        async with self.db.session() as s:
            rows = list(
                (
                    await s.execute(
                        columns.where(
                            PaymentRecord.status.in_(("initialized", "pending")),
                            PaymentRecord.created_at < cutoff,
                        )
                        .order_by(PaymentRecord.created_at)
                        .limit(limit)
                    )
                ).all()
            )
            if len(rows) < limit:  # with room to spare: the abandoned and failed ones, now and then for a day
                rows += (
                    await s.execute(
                        columns.where(
                            PaymentRecord.status.in_(("abandoned", "failed")),
                            PaymentRecord.created_at > now - GIVE_UP_AFTER,
                            PaymentRecord.updated_at < now - ASK_AGAIN_AFTER,
                        )
                        .order_by(PaymentRecord.updated_at)
                        .limit(limit - len(rows))
                    )
                ).all()
        checked = errors = unanswered = abandoned = 0
        for ref, created_at in rows:
            still_open = True
            try:
                view = await self.verify_reference(ref, source="reconcile")
                checked += 1
                still_open = view["status"] in ("initialized", "pending")
            except Exception as exc:
                errors += 1
                silent = isinstance(exc, PaymentProviderError) and not has_none(exc)
                unanswered += silent and _aware(created_at) < cutoff - older_than
                logger.exception("reconcile failed", extra={"extra_fields": {"reference": ref}})
            # The oldest rows are asked about first: one that never gets an answer (the gateway does not know
            # it, or keeps failing) would hold its place for ever and newer payments would never be reached.
            if still_open and now - _aware(created_at) > GIVE_UP_AFTER:
                abandoned += await self._abandon(ref)
        return {"checked": checked, "errors": errors, "unanswered": unanswered, "abandoned": abandoned}

    async def _abandon(self, reference: str) -> int:
        """Stop asking about a checkout nobody finished. If it is paid after all, the gateway's webhook (or the
        payer's app) still verifies it, and money for an order that has gone is refunded as usual."""
        async with self.db.transaction() as s:
            row = await s.scalar(
                select(PaymentRecord).where(PaymentRecord.reference == reference).with_for_update()
            )
            if row is None or row.status not in ("initialized", "pending"):
                return 0
            row.status = "abandoned"
            row.failure_reason = "No payment was confirmed within a day"
            row.updated_at = utcnow()
            return 1

    # ============================================================================ refunds
    async def create_refund(
        self,
        *,
        order_id: str,
        amount_kobo: int,
        reason: str,
        liability: Liability,
        stage: Stage,
        requested_by: str,
        idempotency_key: str,
        auto_approve: bool,
        payment_id: str | None = None,
        requested_by_name: str | None = None,
        reason_code: str | None = None,
        parts: Mapping[str, int] | None = None,
        lines: Sequence[Mapping[str, int]] = (),
        shop_kobo: int = 0,
        rider_kobo: int = 0,
        ticket_id: str | None = None,
    ) -> dict[str, Any]:
        """Refund an order. A split-bill group order (several share payments) is refunded to every payer in
        proportion to what they still have paid in; approval is decided on the whole amount. `payment_id`: only this payment.
        `reason_code`, `parts`, `lines`, `shop_kobo` and `rider_kobo` are a plan of domain/refunds.py."""
        wanted = Wanted(
            order_id=order_id,
            reason=reason,
            liability=liability,
            stage=stage,
            requested_by=requested_by,
            requested_by_name=requested_by_name,
            reason_code=reason_code,
            lines=tuple(lines),
            shop_kobo=shop_kobo,
            rider_kobo=rider_kobo,
            ticket_id=ticket_id,
        )
        return await self._refund(
            wanted,
            amount_kobo,
            idempotency_key,
            auto_approve=auto_approve,
            payment_id=payment_id,
            parts=parts,
        )

    async def refund_sold_out(
        self, order: Order, change: OrderChange, *, paid_with: str | None, reason: str
    ) -> str:
        """What the order costs less goes back to whoever paid for it, out of their own payment (`paid_with`: its reference,
        when friends split the bill). Their bank can have given them the money first: then that is how it went back. Gives the
        refund that settles it."""
        key = f"order:{order.id}:refund:{change.id}"
        async with self.db.session() as s:
            if made := await s.scalar(select(RefundRecord.id).where(RefundRecord.idempotency_key == key)):
                return made
            shares = await self._shares(order)
            payments = await s.scalars(
                select(PaymentRecord)
                .where(PaymentRecord.order_id == order.id, PaymentRecord.status == "succeeded")
                .order_by(PaymentRecord.created_at)
            )
            payment = next(
                (
                    p
                    for p in payments
                    if (p.reference == paid_with if paid_with else _for_order(p, order, shares))
                ),
                None,
            )
            if payment is None:
                raise ValidationFailed("Order has no captured payment to refund")
            rows = (await self._refunds_of(s, [payment]))[payment.id]
            if made := next((r.id for r in rows if r.idempotency_key == key), None):
                return made  # by another server, a moment ago
            # Read after the refunds: whatever else was paid back is off this order's price already.
            latest = await self.repos.orders.get(order.id) or order
            owed = _standing(payment, latest, shares, rows).owed
            there = await self._refundable(s, payment)
        kobo = min(change.refund_kobo, owed, there)
        if kobo <= 0:
            bank = [r.id for r in rows if r.reason_code == "chargeback"]
            if owed or not bank:
                raise ValidationFailed(
                    "Refund exceeds the refundable amount", details={"refundable_kobo": max(0, there)}
                )
            return bank[-1]
        refund = await self.create_refund(
            order_id=order.id,
            amount_kobo=kobo,
            reason=reason,
            liability="platform",
            stage="before_completion",  # what is refunded was never earned by anybody, whenever it is refunded
            requested_by="system",
            idempotency_key=key,
            auto_approve=True,
            payment_id=payment.id,
            reason_code=SMALLER_ORDER,
            parts=change.refund_parts if kobo == change.refund_kobo else spread(kobo, change.refund_parts),  # type: ignore[arg-type]
        )
        return str(refund["id"])

    async def _refund(
        self,
        wanted: Wanted,
        amount_kobo: int,
        idempotency_key: str,
        *,
        auto_approve: bool,
        payment_id: str | None,
        parts: Mapping[str, int] | None,
    ) -> dict[str, Any]:
        assert wanted.order_id is not None
        order_id = wanted.order_id
        approved = auto_approve or (0 < amount_kobo <= self.refund_auto_approve_limit)
        shares = (
            await self._split_refund(order_id, amount_kobo, idempotency_key) if payment_id is None else None
        )
        if not shares:
            return await self._create_refund(
                wanted, amount_kobo, idempotency_key, approved=approved, payment_id=payment_id, parts=parts
            )
        shares = {pid: part for pid, part in shares.items() if part > 0}
        given = share_of(parts, list(shares.values())) if parts else [None] * len(shares)  # type: ignore[arg-type]
        views = []
        for (pid, part), its_parts in zip(shares.items(), given, strict=True):
            views.append(
                await self._create_refund(
                    wanted,
                    part,
                    f"{idempotency_key}:{pid}",
                    approved=approved,
                    payment_id=pid,
                    parts=its_parts,
                    process=False,
                )
            )
            # The things of the order, and what the shop and the rider get, are written down once.
            wanted = replace(wanted, lines=(), shop_kobo=0, rider_kobo=0)
        # Record every part before paying any out, so the order moves on only with the last one.
        if approved:
            views = [await self.process_refund(v["id"]) for v in views]
        return views[0]

    async def give_back(
        self,
        wanted: Wanted,
        amount_kobo: int,
        idempotency_key: str,
        *,
        auto_approve: bool,
        payment_id: str | None = None,
        parts: Mapping[str, int] | None = None,
    ) -> dict[str, Any] | None:
        """The refund that an order's status change asked for, or the money of a payment that no order needs. The customer's
        bank can have taken money back meanwhile: then only what is left goes back from us, and None says that nothing was."""
        order = await self.repos.orders.get(str(wanted.order_id))
        if order is None:
            raise NotFound("Order not found")
        if order.completed_at is not None and order.settled_at is None:
            # The event that pays the shop and the rider got lost, and the sweep only looks for completed orders.
            await self.settle_completed_order(order)
        async with self.db.session() as s:
            recorded, left = await self._on_record(s, order, idempotency_key, payment_id)
            most = sum(recorded.values()) + left
            if amount_kobo > most:
                there = left_of(order, await self._taken(s, order))
                parts = None if payment_id else spread(min(most, sum(there.values())), there)
                amount_kobo = most
        if amount_kobo <= 0:
            return None
        return await self._refund(
            wanted,
            amount_kobo,
            idempotency_key,
            auto_approve=auto_approve,
            payment_id=payment_id,
            parts=parts,
        )

    async def make_good(self, order_id: str, event_id: str, asked: Mapping[str, Any]) -> None:
        """All of the money for an order that ended early is back with the customer. Their bank can have been first: then the
        refund that this step `asked` for was never written down, and nobody agreed to it. The shop that cooked the order,
        the rider who came and whoever drove a waybill to the other city are paid all the same, unless finance said no."""
        shop_kobo = int(asked.get("refund_shop_kobo") or 0)
        rider_kobo = int(asked.get("refund_rider_kobo") or 0)
        async with self.db.transaction() as s:
            # Locked as for the settlement, which pays them when the order arrives after all.
            await s.execute(
                select(PaymentRecord.id)
                .where(PaymentRecord.order_id == order_id)
                .order_by(PaymentRecord.created_at)
                .with_for_update()
            )
            refused = await s.scalar(
                select(RefundRecord.id)
                .where(_asked_for_with(refund_key(order_id, event_id)), RefundRecord.status == "rejected")
                .limit(1)
            )
            if refused is None:
                await self._pay_all_the_same(
                    s, order_id, shop_kobo, rider_kobo, reason_code=asked.get("refund_reason_code")
                )

    async def _on_record(
        self, s: AsyncSession, order: Order, key: str, payment_id: str | None = None
    ) -> tuple[dict[str, int], int]:
        """What is on record of the refund with this key, by payment, whatever became of it; and how much is left of the
        payments that it could still go back to."""
        paid = await s.scalars(
            select(PaymentRecord).where(
                PaymentRecord.order_id == order.id, PaymentRecord.status == "succeeded"
            )
        )
        payments = [p for p in paid if payment_id in (None, p.id)]
        if payment_id is None:
            room = await self._room(s, order, payments)
        else:
            room = {p.id: max(0, await self._refundable(s, p)) for p in payments}
        # Read last: a part that another server writes down in this moment is on record here, or still in its payment's room.
        rows = await s.execute(
            select(RefundRecord.payment_id, RefundRecord.amount_kobo).where(_asked_for_with(key))
        )
        recorded = {pid: int(kobo) for pid, kobo in rows}
        return recorded, sum(kobo for pid, kobo in room.items() if pid not in recorded)

    async def _split_refund(self, order_id: str, amount_kobo: int, key: str) -> dict[str, int] | None:
        """What each payer gets back. Events arrive at least once, so a refund may be asked for again: the parts on
        record under this key stay as they are, and only what is still missing is divided over the others."""
        order = await self.repos.orders.get(order_id)
        async with self.db.session() as s:
            shares = list(
                (
                    await s.execute(
                        select(PaymentRecord)
                        .where(
                            PaymentRecord.order_id == order_id,
                            PaymentRecord.status == "succeeded",
                            PaymentRecord.purpose == "group_share",
                        )
                        .order_by(PaymentRecord.created_at)
                    )
                ).scalars()
            )
            if not shares or order is None:
                return None
            room = await self._room(s, order, shares)
            # Read last: were the same request being written now, its parts would be missing here only if they are
            # missing above too, and then both divide it the same way and only one of them is saved.
            part_of = {f"{key}:{p.id}": p.id for p in shares}
            recorded = {
                part_of[row.idempotency_key]: row.amount_kobo
                for row in await s.execute(
                    select(RefundRecord.idempotency_key, RefundRecord.amount_kobo).where(
                        RefundRecord.idempotency_key.in_(list(part_of))
                    )
                )
            }
            missing = amount_kobo - sum(recorded.values())
            if recorded and missing <= 0:
                return recorded
        left = {pid: kobo for pid, kobo in room.items() if pid not in recorded}
        if missing <= 0 or missing > sum(left.values()):
            raise ValidationFailed(
                "Refund exceeds the refundable amount", details={"refundable_kobo": sum(left.values())}
            )
        return recorded | allocate({pid: v for pid, v in left.items() if v > 0}, missing)

    async def _create_refund(
        self,
        wanted: Wanted,
        amount_kobo: int,
        idempotency_key: str,
        *,
        approved: bool,
        payment_id: str | None,
        parts: Mapping[str, int] | None = None,
        process: bool = True,
    ) -> dict[str, Any]:
        written = select(RefundRecord).where(RefundRecord.idempotency_key == idempotency_key)
        async with self.db.transaction() as s:
            existing = await s.scalar(written)
            if existing is None:
                # Asked for twice at the same moment, the other one writes it down while we wait for the payment.
                await s.execute(self._paid(wanted.order_id, payment_id))
                existing = await s.scalar(written)
            if existing is not None:
                return refund_view(existing)
            refund = await self._add_refund(
                s, wanted, amount_kobo, idempotency_key, approved=approved, payment_id=payment_id, parts=parts
            )
        if wanted.reason_code in OTHER_PAYMENT:
            await self.relay.relay_pending()
        if approved and process:
            return await self.process_refund(refund.id)
        return refund_view(refund)

    @staticmethod
    def _paid(order_id: str | None, payment_id: str | None) -> Select[tuple[PaymentRecord]]:
        """The payments that a refund can go back to, kept from everybody else until the transaction ends."""
        stmt = select(PaymentRecord).where(PaymentRecord.status == "succeeded")
        if order_id is not None:
            stmt = stmt.where(PaymentRecord.order_id == order_id)
        if payment_id or order_id is None:
            stmt = stmt.where(PaymentRecord.id == payment_id)
        stmt = stmt.order_by(PaymentRecord.created_at).with_for_update()
        return stmt.execution_options(populate_existing=True)

    async def _add_refund(
        self,
        s: AsyncSession,
        wanted: Wanted,
        amount_kobo: int,
        idempotency_key: str,
        *,
        approved: bool,
        payment_id: str | None,
        parts: Mapping[str, int] | None = None,
    ) -> RefundRecord:
        order_id = wanted.order_id
        captured = list((await s.execute(self._paid(order_id, payment_id))).scalars())
        if not captured:
            raise ValidationFailed("Order has no captured payment to refund")
        payment = captured[-1]
        if len(captured) > 1 and order_id:  # several payments for one order: refund the one it is paid with
            order = await self.repos.orders.get(order_id)
            ref = order.payment.reference if order else None
            payment = next((p for p in captured if p.reference == ref), payment)
        refundable = await self._refundable(s, payment)
        if amount_kobo <= 0 or amount_kobo > refundable:
            raise ValidationFailed(
                "Refund exceeds the refundable amount", details={"refundable_kobo": refundable}
            )
        now = utcnow()
        refund = RefundRecord(
            id=new_id(),
            payment_id=payment.id,
            order_id=order_id,
            amount_kobo=amount_kobo,
            reason=wanted.reason[:1000],
            reason_code=wanted.reason_code,
            parts=dict(parts) if parts else None,
            lines=[dict(line) for line in wanted.lines] or None,
            shop_kobo=wanted.shop_kobo,
            rider_kobo=wanted.rider_kobo,
            liability=wanted.liability,
            stage=wanted.stage,
            status="approved" if approved else "requested",
            requested_by=wanted.requested_by,
            requested_by_name=(wanted.requested_by_name or "")[:120] or None,
            ticket_id=wanted.ticket_id,
            decided_by="system" if approved else None,
            decided_at=now if approved else None,
            idempotency_key=idempotency_key,
        )
        s.add(refund)
        await s.flush()
        AuditLog.add(
            s,
            actor_id=wanted.requested_by,
            actor_roles=[],
            action="refund.requested",
            resource_type="order" if order_id else "payment",
            resource_id=order_id or payment.id,
            details={
                "refund_id": refund.id,
                "amount_kobo": amount_kobo,
                "auto_approved": approved,
                "reason_code": wanted.reason_code,
                "liability": wanted.liability,
            },
        )
        if approved:
            await self._pay_all_the_same(
                s,
                refund.order_id,
                refund.shop_kobo,
                refund.rider_kobo,
                refund_id=refund.id,
                reason_code=refund.reason_code,
            )
            if wanted.reason_code in OTHER_PAYMENT:
                await self._news(s, "refund.approved", refund)  # nobody expects this one: they are told
        return refund

    @staticmethod
    async def _refundable(s: AsyncSession, payment: PaymentRecord) -> int:
        """What is left of a payment, less what its other refunds hold."""
        held = await s.scalar(
            select(func.coalesce(func.sum(RefundRecord.amount_kobo), 0)).where(
                RefundRecord.payment_id == payment.id, RefundRecord.status.in_(HELD_REFUNDS)
            )
        )
        return payment.amount_kobo - payment.refunded_kobo - int(held or 0)

    async def _pay_all_the_same(
        self, s: AsyncSession, order_id: str | None, shop_kobo: int, rider_kobo: int, **facts: str | None
    ) -> None:
        """The shop that cooked an order which came to nothing, and the rider who came for it: they are paid as soon as
        the refund is agreed to, and don't wait for the customer's bank. An order's refund can be asked for more than once
        (a part was refused, or a bank took some of the money first), and they are paid for the order once. Called with a
        payment of the order locked, like its settlement."""
        order = await self.repos.orders.get(order_id) if order_id else None
        if order is None or await self.ledger.credited(s, f"order:{order.id}:settlement"):
            return  # it did arrive, and they were paid for it
        if order.waybill is not None and facts.get("reason_code") not in APART:
            if kobo := long_haul(order):
                await self.ledger.post(
                    s,
                    kind="compensation",
                    idempotency_key=f"order:{order.id}:compensation:carrier",
                    postings=postings.carrier_paid_all_the_same(order.waybill.carrier_id, kobo),
                    created_by="payments",
                    reference=order.short_code,
                    order_id=order.id,
                    description=f"Waybill {order.waybill.tracking_code} was carried, and ended early",
                    metadata=facts,
                )
            return
        if not (shop_kobo or rider_kobo):
            return
        has = await self.ledger.compensated(s, order.id)
        shop_has = has.get(f"liability:restaurant:{order.restaurant_id}", 0)
        rider_has = has.get(postings.rider_account(order.rider_id), 0) if order.rider_id else 0
        shop_kobo = max(0, shop_kobo - shop_has)
        rider_kobo = max(0, rider_kobo - rider_has) if order.rider_id else 0
        if not (shop_kobo or rider_kobo):
            return
        await self.ledger.post(
            s,
            kind="compensation",
            idempotency_key=f"order:{order.id}:compensation:{shop_has + shop_kobo}:{rider_has + rider_kobo}",
            postings=postings.paid_all_the_same(
                restaurant_id=order.restaurant_id,
                shop_kobo=shop_kobo,
                rider_id=order.rider_id,
                rider_kobo=rider_kobo,
            ),
            created_by="payments",
            reference=order.short_code,
            order_id=order.id,
            description=f"Order {order.short_code} ended early: paid all the same",
            metadata=facts,
        )
        add_outbox_event(
            s,
            "order.paid_all_the_same",
            {
                "order_id": order.id,
                "shop_kobo": shop_kobo,
                "rider_id": order.rider_id,
                "rider_kobo": rider_kobo,
                "with_before": shop_has + rider_has + shop_kobo + rider_kobo,
            },
        )

    async def _news(self, s: AsyncSession, topic: str, rec: RefundRecord, **more: Any) -> None:
        """Tells the platform, and through it whoever paid, how a refund is getting on."""
        payment = await s.get(PaymentRecord, rec.payment_id)
        assert payment is not None
        add_outbox_event(
            s,
            topic,
            {
                "order_id": rec.order_id,
                "refund_id": rec.id,
                "customer_id": payment.customer_id,
                "amount_kobo": rec.amount_kobo,
                "channel": payment.channel,
                "sent_to": rec.sent_to,
                "payment_id": payment.id,
                "payment_reference": payment.reference,
                "payment_purpose": payment.purpose,
                "reason_code": rec.reason_code,
                "ticket_id": rec.ticket_id,
                **more,
            },
        )

    async def went_back(self, payment_id: str) -> bool:
        """All of a payment is with the customer again."""
        async with self.db.session() as s:
            payment = await s.get(PaymentRecord, payment_id)
            return payment is not None and payment.refunded_kobo >= payment.amount_kobo

    async def left_of(self, reference: str) -> int | None:
        """What a payment still has: no refund of it was made or is on its way."""
        async with self.db.session() as s:
            payment = await s.scalar(select(PaymentRecord).where(PaymentRecord.reference == reference))
            return None if payment is None else max(0, await self._refundable(s, payment))

    async def taken(self, order: Order) -> Taken:
        """What the refunds of an order gave back already, or will. A payment that was made twice went back by itself, and
        what was refunded because something was sold out is no longer in its price: neither takes from the order."""
        async with self.db.session() as s:
            return await self._taken(s, order)

    async def _taken(self, s: AsyncSession, order: Order, *, made: bool = False) -> Taken:
        """`made`: only what is back with the customer, not what is only asked for or on its way."""
        counts = RefundRecord.status == "succeeded" if made else RefundRecord.status.not_in(ENDED_REFUNDS)
        rows = (
            await s.execute(
                select(RefundRecord, PaymentRecord)
                .join(PaymentRecord, PaymentRecord.id == RefundRecord.payment_id)
                .where(RefundRecord.order_id == order.id, counts)
                .order_by(RefundRecord.created_at)
            )
        ).all()
        shares = await self._shares(order)
        # What went back twice, from us and from a bank, is off the order once: the other friends' money is still there.
        most: dict[str, int] = {}
        counted = []
        for rec, payment in rows:
            if rec.reason_code in APART:
                continue
            left = most.setdefault(payment.id, _pays(payment, order, shares))
            parts, kobo = rec.parts, rec.amount_kobo if rec.parts is None else sum(rec.parts.values())
            if kobo > left:
                parts, kobo = (None if parts is None else spread(left, parts)), left  # type: ignore[arg-type]
            most[payment.id] = left - kobo
            if kobo:
                counted.append({"amount_kobo": kobo, "parts": parts, "lines": rec.lines})
        return taken_by(order, counted)

    async def gone_back(self, order: Order) -> GoneBack:
        """How far the refunds of an order are, as it is on record now. What went back because something was sold out is
        left out: the order's price says so already."""
        async with self.db.session() as s:
            payments = list(
                await s.scalars(
                    select(PaymentRecord).where(
                        PaymentRecord.order_id == order.id, PaymentRecord.status == "succeeded"
                    )
                )
            )
            rows = await self._refunds_of(s, payments)
        shares, total = await self._shares(order), order.breakdown.total_kobo
        back = price = 0
        to: dict[str, int] = {}
        states: list[str] = []
        for p in payments:
            stands = _standing(p, order, shares, rows[p.id], made=True)
            if stands.price > 0:
                back, price = back + stands.off, price + stands.price
                to[p.customer_id] = to.get(p.customer_id, 0) + stands.off
                states += [r.status for r in rows[p.id] if r.reason_code not in APART]
        return GoneBack(
            amount_kobo=min(back, total),
            to=to,
            in_full=back >= min(price, total) if price else total == 0,
            under_way=sum(state in HELD_REFUNDS for state in states),
            ended=sum(state in ENDED_REFUNDS for state in states),
        )

    async def _own_request(self, principal: Principal, refund_id: str) -> bool:
        """Two people look at money that goes out: whoever asked for a refund can't agree to it. Only when nobody else on the
        team could do it do they decide alone, and then the record says so."""
        async with self.db.session() as s:
            asked = await s.scalar(select(RefundRecord.requested_by).where(RefundRecord.id == refund_id))
        if asked != principal.uid:
            return False
        try:
            others = self.others_who_may is None or await self.others_who_may(
                principal.uid, Permission.REFUNDS_APPROVE
            )
        except Exception as exc:
            logger.exception("the team could not be read")
            raise ServiceUnavailable(
                "We could not see who else is on the team. Please try again in a moment."
            ) from exc
        if others:
            raise OwnRequest(
                "You asked for this refund yourself. Somebody else who looks after the money has to agree to it."
            )
        return True

    async def decide_refund(
        self,
        principal: Principal,
        refund_id: str,
        *,
        approve: bool,
        note: str | None,
        provider_refund_id: str | None = None,
    ) -> dict[str, Any]:
        """Finance agrees to a refund that somebody asked for, or not. `provider_refund_id`: it was made on the provider's
        own pages already, under this number, so nothing is sent; it only gets on the books."""
        require(principal, Permission.REFUNDS_APPROVE)
        own = approve and await self._own_request(principal, refund_id)
        number = (provider_refund_id or "").strip()
        made = await self._made_elsewhere(refund_id, number) if approve and number else None
        async with self.db.transaction() as s:
            rec = await locked(s, RefundRecord, refund_id)
            if rec is None:
                raise NotFound("Refund not found")
            if rec.status != "requested":
                raise ValidationFailed(f"This refund is already {SO_FAR[rec.status]}")
            payment = await locked(s, PaymentRecord, rec.payment_id)
            assert payment is not None
            if made is not None and number in await self._numbers_taken(s, payment):
                raise ValidationFailed(  # a colleague has just closed another one with it
                    "That number belongs to another refund", details={"field": "provider_refund_id"}
                )
            rec.status = "approved" if approve else "rejected"
            rec.decided_by = principal.uid
            rec.decided_by_name = (principal.name or "")[:120] or None
            rec.decided_at = utcnow()
            rec.decision_note = (note or "").strip()[:1000] or None
            AuditLog.add(
                s,
                actor_id=principal.uid,
                actor_roles=principal.audit_roles(),
                action="refund.approved" if approve else "refund.rejected",
                resource_type="refund",
                resource_id=rec.id,
                details={
                    "order_id": rec.order_id,
                    "amount_kobo": rec.amount_kobo,
                    "note": (rec.decision_note or "")[:300],
                    **({"own_request": True} if own else {}),
                },
            )
            send = approve and (made is not None or await self._fits(s, rec, payment))
            if made is not None:
                rec.status, rec.provider_refund_id, rec.sent_at = "processing", number, utcnow()
            if approve:
                await self._pay_all_the_same(
                    s,
                    rec.order_id,
                    rec.shop_kobo,
                    rec.rider_kobo,
                    refund_id=rec.id,
                    reason_code=rec.reason_code,
                )
            if send:
                await self._news(s, "refund.approved", rec)
            elif approve:
                await self._call_off(s, payment, rec)
            else:
                await self._news(s, "refund.rejected", rec, decided_by=principal.uid, note=rec.decision_note)
            view = refund_view(rec)
        if send and made is None:
            return await self.process_refund(refund_id)
        await self.relay.relay_pending()
        if made is None:
            return view
        await self._stands(refund_id, made.status)
        return await self._refund_now(refund_id)

    async def ask_to_give_back(
        self, principal: Principal, payment_id: str, *, reason: str, amount_kobo: int | None
    ) -> dict[str, Any]:
        """Our team asks for the money of a Yummy Chops Plus period to go back, which no order's page can do: all that is left
        of it, or a part. Somebody who looks after the money agrees to it on the Refunds page, or gives its number at the
        provider when it was made there. The same asked again is the same request."""
        require(principal, Permission.REFUNDS_REQUEST)
        async with self.db.transaction() as s:
            payment = await locked(s, PaymentRecord, payment_id)
            if payment is None:
                raise NotFound("Payment not found")
            if payment.purpose != "plus":
                raise ValidationFailed("This was paid for an order. Ask for its refund on the order's page")
            if payment.status != "succeeded":
                raise ValidationFailed("Only a payment that arrived, and fits, can be given back here")
            rec = await s.scalar(
                select(RefundRecord)
                .where(
                    RefundRecord.payment_id == payment.id,
                    RefundRecord.status == "requested",
                    RefundRecord.requested_by == principal.uid,
                    RefundRecord.reason == reason,
                )
                .limit(1)
            )
            if rec is None or (amount_kobo or rec.amount_kobo) != rec.amount_kobo:
                left = await self._refundable(s, payment)
                if left <= 0:
                    raise ValidationFailed(
                        "Nothing is left of this payment: it went back, or its refund waits on the Refunds page"
                    )
                wanted = Wanted(
                    order_id=None,
                    reason=reason,
                    liability="platform",
                    stage="before_completion",
                    requested_by=principal.uid,
                    requested_by_name=principal.name,
                    reason_code="other",
                )
                key = f"payment:{payment.id}:asked:{new_id()}"
                rec = await self._add_refund(
                    s, wanted, amount_kobo or left, key, approved=False, payment_id=payment.id
                )
            return refund_view(rec)

    async def _made_elsewhere(self, refund_id: str, number: str, *, part: bool = False) -> RefundResult:
        """Somebody made this refund on the provider's own pages. The provider has to say so itself: by its number there, and
        about the same payment and amount (`part`: or less). And it is not one of ours already."""
        async with self.db.session() as s:
            rec = await s.get(RefundRecord, refund_id)
        if rec is None:
            raise NotFound("Refund not found")
        field = {"field": "provider_refund_id"}
        if number != rec.provider_refund_id and await self._numbers_on_record([number]):
            raise ValidationFailed("That number belongs to another refund", details=field)
        made = await self._look_up(rec, number, by_hand=True, part=part)
        if made.status == "failed":
            raise ValidationFailed(
                "The payment provider says that this refund failed, so no money went back", details=field
            )
        return made

    async def _part_made(
        self, principal: Principal, refund_id: str, made: RefundResult, note: str
    ) -> dict[str, Any]:
        """Somebody gave a part of this refund back on the provider's own pages, so that the provider refused to send all of
        it. That part gets on our books under its number there, the rest goes out, and this one ends: each is a refund of its
        own. Returns the one that still has to arrive."""
        part, number = int(made.amount_kobo or 0), str(made.provider_refund_id)
        async with self.db.transaction() as s:
            rec = await locked(s, RefundRecord, refund_id)
            if rec is None or rec.status != "failed":
                raise ValidationFailed("Somebody else has just decided about this refund")
            payment = await locked(s, PaymentRecord, rec.payment_id)
            assert payment is not None
            if number in await self._numbers_taken(s, payment):
                raise ValidationFailed(
                    "That number belongs to another refund", details={"field": "provider_refund_id"}
                )
            rec.status = "called_off"
            rec.provider_note = f"{format_naira(part)} of it had gone back on the payment provider's own pages; the rest is a refund of its own"
            rec.decision_note = "\n".join(x for x in (rec.decision_note, note) if x)[:1000]
            await s.flush()
            first = spread(part, rec.parts, [p for p in PARTS if rec.parts.get(p)]) if rec.parts else {}  # type: ignore[arg-type]
            left = {p: kobo - first.get(p, 0) for p, kobo in (rec.parts or {}).items()}  # type: ignore[call-overload]
            wanted = _again(rec)
            there = await self._add_refund(
                s,
                replace(wanted, lines=()),
                part,
                f"part:{payment.provider}:{number}",
                approved=True,
                payment_id=payment.id,
                parts=first or None,  # type: ignore[arg-type]
            )
            there.status, there.provider_refund_id, there.sent_at = "processing", number, utcnow()
            rows = [there]
            if (rest := min(rec.amount_kobo - part, await self._refundable(s, payment))) > 0:
                parts = {p: kobo for p, kobo in left.items() if kobo} or None
                rows.append(
                    await self._add_refund(
                        s,
                        wanted,
                        rest,
                        f"rest:{rec.id}",
                        approved=True,
                        payment_id=payment.id,
                        parts=parts,
                    )
                )
            for row in rows:
                row.decided_by, row.decided_by_name = principal.uid, (principal.name or "")[:120] or None
            AuditLog.add(
                s,
                actor_id=principal.uid,
                actor_roles=principal.audit_roles(),
                action="refund.part_made",
                resource_type="refund",
                resource_id=rec.id,
                details={
                    "order_id": rec.order_id,
                    "amount_kobo": rec.amount_kobo,
                    "part_kobo": part,
                    "note": note[:300],
                    "provider_refund_id": number,
                },
            )
            await self._news(s, "refund.called_off", rec)
        await self.relay.relay_pending()
        await self._stands(there.id, made.status)
        if len(rows) == 1:
            return await self._refund_now(there.id)
        return await self.process_refund(rows[1].id)

    async def _fits(self, s: AsyncSession, rec: RefundRecord, payment: PaymentRecord) -> bool:
        """The payment still has what this refund gives back, besides what others that are agreed to take from it. Asked
        under the locks of both, right before money goes out: the customer's bank can take a payment back at any time."""
        rows = (await self._refunds_of(s, [payment]))[payment.id]
        others = sum(
            r.amount_kobo for r in rows if r.id != rec.id and r.status in ("approved", *SENT_REFUNDS)
        )
        if rec.amount_kobo > payment.amount_kobo - payment.refunded_kobo - others:
            return False
        if rec.reason_code not in APART or not any(r.reason_code == "chargeback" for r in rows):
            return True
        # The payment has room, but it can be the order's: what the bank took was first of all this money.
        order = await self.repos.orders.get(rec.order_id) if rec.order_id else None
        shares = await self._shares(order) if order else []
        return rec.amount_kobo <= _standing(payment, order, shares, rows, but=rec).owed

    async def _call_off(self, s: AsyncSession, payment: PaymentRecord, *refunds: RefundRecord) -> None:
        """The money went back another way before these refunds of a payment were sent: nothing goes out for them any more.
        When that was only a part of it, what is still owed is a refund of its own."""
        for rec in refunds:
            rec.status = "called_off"
            rec.provider_note = "not sent: this money had gone back another way already"
            AuditLog.add(
                s,
                actor_id="system",
                actor_roles=["system"],
                action="refund.called_off",
                resource_type="refund",
                resource_id=rec.id,
                details={"order_id": rec.order_id, "amount_kobo": rec.amount_kobo},
            )
        await s.flush()
        for rec in refunds:
            if rest := await self._add_rest(s, payment, rec):
                rec.provider_note = f"{rec.provider_note}, all but {format_naira(rest)}"
            await self._news(s, "refund.called_off", rec)

    async def _add_rest(self, s: AsyncSession, payment: PaymentRecord, rec: RefundRecord) -> int:
        """What is still owed of a refund that was called off. A payment that no order needs, and what something cost that was
        sold out, go back in any case: that is sent by the sweep. Anything else finance decides about again."""
        order = await self.repos.orders.get(rec.order_id) if rec.order_id else None
        rows = (await self._refunds_of(s, [payment]))[payment.id]
        owed = rec.reason_code in APART
        if owed:
            shares = await self._shares(order) if order else []
            kobo = _standing(payment, order, shares, rows).owed
        elif rec.stage == "after_completion":
            # They were to get this much, and have a part of it from their bank.
            asked = _aware(rec.created_at)
            since = [r for r in rows if r.reason_code == "chargeback" and _aware(r.created_at) >= asked]
            kobo = rec.amount_kobo - sum(r.amount_kobo for r in since)
        else:  # an order that never arrives is paid back in full
            kobo = rec.amount_kobo
        kobo = min(kobo, rec.amount_kobo, await self._refundable(s, payment))
        if kobo <= 0:
            return 0
        parts = rec.parts
        if parts and order is not None:
            left = parts if owed else left_of(order, await self._taken(s, order))
            parts = spread(kobo, left, [p for p in PARTS if parts.get(p)])  # type: ignore[arg-type, assignment]
        await self._add_refund(
            s,
            _again(rec),
            kobo,
            f"rest:{rec.id}",
            approved=owed,
            payment_id=payment.id,
            parts=parts,
        )
        return kobo

    async def retry_refund(self, principal: Principal, refund_id: str) -> dict[str, Any]:
        """Finance sends a failed refund again (the provider refused it, or could not be reached). The provider is asked
        about every attempt before, and has the last word: one that was made after all, or is still being made, is not sent
        a second time. While it cannot be asked, nothing is sent."""
        require(principal, Permission.REFUNDS_APPROVE)
        async with self.db.session() as s:
            rec = await s.get(RefundRecord, refund_id)
        if rec is None:
            raise NotFound("Refund not found")
        if rec.status != "failed":
            raise ValidationFailed(
                f"Only a refund that could not be made can be tried again; this one is {SO_FAR[rec.status]}"
            )
        asked, before = utcnow(), await self._attempts_say(rec)
        if before is not None and before.status != "failed":
            await self._stands(refund_id, before.status, number=before.provider_refund_id, asked=asked)
            return await self._refund_now(refund_id)
        async with self.db.transaction() as s:
            rec = await locked(s, RefundRecord, refund_id)
            if rec is None or rec.status != "failed":
                raise ValidationFailed("Somebody else has just tried this refund again")
            payment = await locked(s, PaymentRecord, rec.payment_id)
            assert payment is not None
            if await self._fits(s, rec, payment):
                rec.status = "approved"
                # A new attempt: how the last one ended says nothing about it.
                before_it = [*(rec.former_numbers or ()), *filter(None, [rec.provider_refund_id])]
                rec.former_numbers = before_it or None
                rec.provider_refund_id = rec.sent_at = rec.stopped_at = rec.provider_note = None
                AuditLog.add(
                    s,
                    actor_id=principal.uid,
                    actor_roles=principal.audit_roles(),
                    action="refund.retried",
                    resource_type="refund",
                    resource_id=rec.id,
                    details={"order_id": rec.order_id, "amount_kobo": rec.amount_kobo},
                )
            else:
                await self._call_off(s, payment, rec)
        await self.relay.relay_pending()
        return await self.process_refund(refund_id)

    async def settle_unanswered_refund(
        self,
        principal: Principal,
        refund_id: str,
        *,
        made: bool,
        note: str,
        provider_refund_id: str | None = None,
    ) -> dict[str, Any]:
        """Finance looked a refund up at the payment provider, which never said how it ended (or gave no answer when it
        was sent). Nobody's word is taken for it: the provider is asked first, and what it says counts. Only a refund it
        knows nothing about, an hour after it was sent, may be called not made (and then be tried again). Where we can't
        read the provider's list, only a number that it has for this payment is an answer. Of one that failed, somebody may
        have given a part back there: the rest goes out then."""
        require(principal, Permission.REFUNDS_APPROVE)
        note = note.strip()
        if len(note) < 5:
            raise ValidationFailed("Say what you found at the payment provider")
        async with self.db.session() as s:
            rec = await s.get(RefundRecord, refund_id)
        if rec is None:
            raise NotFound("Refund not found")
        number, asked = (provider_refund_id or "").strip() or None, utcnow()
        if (
            rec.status == "failed" and made
        ):  # refused by the provider, as somebody had made it on its own pages
            if number is None:
                raise ValidationFailed(
                    "Give the number that this refund has at the payment provider",
                    details={"field": "provider_refund_id"},
                )
            result = await self._made_elsewhere(refund_id, number, part=True)
            if result.amount_kobo is not None and result.amount_kobo < rec.amount_kobo:
                return await self._part_made(principal, refund_id, result, note)
        elif rec.status in SENT_REFUNDS:
            result = await self._ask_about(rec, given=number)
        else:
            raise ValidationFailed(f"This refund is not waiting for the provider: it is {SO_FAR[rec.status]}")
        if result is None:
            async with self.db.session() as s:
                payment = await s.get(PaymentRecord, rec.payment_id)
                assert payment is not None
            if not self.provider(payment.provider).supports_lists:
                name = name_of(payment.provider)
                raise ValidationFailed(
                    f"We can't look through {name}'s refunds ourselves. Find this one on {name}'s own pages and give the "
                    "number that it has there. If it is not there, make it there first",
                    details={"field": "provider_refund_id"},
                )
            if utcnow() - _sent(rec) < ASK_ABOUT_REFUNDS_AFTER:
                raise StillRunning(
                    "This refund was sent less than an hour ago, and the payment provider may still be working on it. "
                    "Look again later"
                )
            if made:
                raise ValidationFailed(
                    "We can't find this refund at the payment provider. Give the number that it has there",
                    details={"field": "provider_refund_id"},
                )
            await self._stands(
                refund_id, "failed", "the payment provider knows of no such refund", asked=asked
            )
        else:
            await self._stands(
                refund_id,
                result.status,
                number=result.provider_refund_id,
                given=rec.status == "failed",
                asked=asked,
            )
            if result.status == "needs_attention":
                raise StillRunning(
                    "The payment provider waits for the customer's bank details. Ask the customer to add them, or "
                    "enter them here"
                )
            if result.status == "pending":
                raise StillRunning("The payment provider is still working on this refund")
        async with self.db.transaction() as s:
            rec = await locked(s, RefundRecord, refund_id)
            assert rec is not None
            rec.decision_note = "\n".join(x for x in (rec.decision_note, note) if x)[:1000]
            AuditLog.add(
                s,
                actor_id=principal.uid,
                actor_roles=principal.audit_roles(),
                action="refund.confirmed_made" if rec.status == "succeeded" else "refund.confirmed_not_made",
                resource_type="refund",
                resource_id=rec.id,
                details={
                    "order_id": rec.order_id,
                    "amount_kobo": rec.amount_kobo,
                    "note": note[:300],
                    "provider_refund_id": rec.provider_refund_id,
                },
            )
            return refund_view(rec)

    async def _at_provider(self, s: AsyncSession, payment: PaymentRecord) -> tuple[str, str | None]:
        """What the provider knows a payment by. Of a mixed cart it only knows the one charge."""
        if payment.parent_id:
            basket = await s.get(PaymentRecord, payment.parent_id)
            if basket is not None:
                return basket.reference, basket.provider_transaction_id or payment.provider_transaction_id
        return payment.reference, payment.provider_transaction_id

    async def _ask_about(self, rec: RefundRecord, given: str | None = None) -> RefundResult | None:
        """What the provider says about a refund that is with it; None when it knows of none. One whose answer got lost is
        looked up on the provider's list, or by the number finance was `given` there."""
        async with self.db.session() as s:
            payment = await s.get(PaymentRecord, rec.payment_id)
            assert payment is not None
            reference, _ = await self._at_provider(s, payment)
            others = await self._numbers_of_charge(s, payment)
            rec = await s.get(RefundRecord, rec.id) or rec  # it may have got its number since it was read
        provider = self.provider(payment.provider)
        number = rec.provider_refund_id
        if number is None and provider.supports_lists:
            listed = await provider.refunds_between(
                _sent(rec) - timedelta(minutes=10), utcnow() + timedelta(minutes=1)
            )
            free = [
                r
                for r in listed
                if (r.reference, r.amount_kobo) == (reference, rec.amount_kobo)
                and not r.dispute
                and r.provider_refund_id not in others
            ]
            if free:
                number = min(free, key=lambda r: FURTHEST.index(r.status)).provider_refund_id
        if number is None and given is not None:
            if given in others or await self._numbers_on_record([given]):
                raise ValidationFailed("That number belongs to another refund")
            return await self._look_up(rec, given, by_hand=True)
        return await self._look_up(rec, number) if number is not None else None

    async def _look_up(
        self, rec: RefundRecord, number: str, *, by_hand: bool = False, part: bool = False
    ) -> RefundResult:
        """What the provider has under this number. It counts for a refund only when it is about the same payment and
        amount (`part`: or less); when somebody typed the number, the provider has to say so."""
        async with self.db.session() as s:
            payment = await s.get(PaymentRecord, rec.payment_id)
            assert payment is not None
            ours = await self._at_provider(s, payment)
        field = {"field": "provider_refund_id"}
        try:
            result = await self.provider(payment.provider).refund_status(number)
        except PaymentProviderError as exc:
            if by_hand and has_none(exc):
                raise ValidationFailed(
                    "The payment provider has no refund with that number", details=field
                ) from exc
            raise
        there = rec.amount_kobo if result.amount_kobo is None else result.amount_kobo
        if there != rec.amount_kobo and not (part and 0 < there < rec.amount_kobo):
            raise ValidationFailed(
                f"Refund {number} at the payment provider is about {format_naira(there)}, "
                f"not {format_naira(rec.amount_kobo)}",
                details=field,
            )
        said = [
            theirs == known
            for theirs, known in zip((result.reference, result.transaction_id), ours, strict=True)
            if theirs and known
        ]
        if not all(said):
            raise ValidationFailed(
                f"Refund {number} at the payment provider is about another payment", details=field
            )
        if by_hand and not said:
            raise ValidationFailed(
                f"The payment provider does not say which payment refund {number} is about", details=field
            )
        return replace(result, provider_refund_id=number)

    async def _attempts_say(self, rec: RefundRecord) -> RefundResult | None:
        """How the attempts at a refund stand at the provider: the one that got furthest. None: it knows of none."""
        numbers = [n for n in (rec.provider_refund_id, *(rec.former_numbers or ())) if n]
        answers = [await self._look_up(rec, number) for number in numbers]
        if rec.provider_refund_id is None and rec.sent_at is not None:
            lost = await self._ask_about(rec)
            answers += [lost] if lost else []
        return min(answers, key=lambda r: FURTHEST.index(r.status), default=None)

    @staticmethod
    async def _numbers_of_charge(s: AsyncSession, payment: PaymentRecord) -> set[str]:
        """Every number that the refunds of a charge have, or had, at the provider."""
        rows = await s.execute(
            select(RefundRecord.provider_refund_id, RefundRecord.former_numbers)
            .join(PaymentRecord, PaymentRecord.id == RefundRecord.payment_id)
            .where(_same_charge(payment))
        )
        return {number for now, before in rows for number in (now, *(before or ())) if number}

    async def _numbers_taken(self, s: AsyncSession, payment: PaymentRecord) -> set[str]:
        """The same, right before a number is written down, with the payment locked. The orders of a mixed cart have payments
        of their own, so the cart's is locked as well: nobody can write a number for the charge down meanwhile."""
        if payment.parent_id:
            await locked(s, PaymentRecord, payment.parent_id)
        return await self._numbers_of_charge(s, payment)

    async def _numbers_on_record(self, numbers: Sequence[str]) -> set[str]:
        async with self.db.session() as s:
            return {
                str(n)
                for n in await s.scalars(
                    select(RefundRecord.provider_refund_id).where(
                        RefundRecord.provider_refund_id.in_(list(numbers))
                    )
                )
            }

    async def refund_to_account(
        self,
        actor: Principal,
        refund_id: str,
        *,
        bank: Mapping[str, str],
        account_number: str,
        account_name: str,
        payer: str | None = None,
    ) -> dict[str, Any]:
        """The provider could not tell which account a payment came from, so the customer named one (or our team did for
        them): the same refund goes on, into that account. `payer`: only a refund of this customer's own payment."""
        async with self.db.session() as s:
            rec = await s.get(RefundRecord, refund_id)
            payment = await s.get(PaymentRecord, rec.payment_id) if rec else None
        if rec is None or payment is None or (payer is not None and payment.customer_id != payer):
            raise NotFound("Refund not found")
        if rec.status == "needs_attention" and rec.provider_refund_id is None:
            # The answer with its number got lost when it was made. It is looked up while we still know when that was.
            asked, found = utcnow(), await self._ask_about(rec)
            if found is None:
                raise StillRunning(
                    "The payment provider is still looking into this refund. Please try again in a few minutes"
                )
            if (
                await self._stands(refund_id, found.status, number=found.provider_refund_id, asked=asked)
                and found.status != "needs_attention"
            ):
                return await self._refund_now(refund_id)  # it needs no account any more
        async with self.db.transaction() as s:
            rec = await locked(s, RefundRecord, refund_id)
            if rec is None or rec.status != "needs_attention" or rec.provider_refund_id is None:
                raise ValidationFailed("This refund does not need bank details")
            paid = await locked(s, PaymentRecord, rec.payment_id)
            assert paid is not None
            send, known = await self._fits(s, rec, paid), rec.provider_refund_id
            provider, before = self.provider(payment.provider), (rec.sent_at, rec.sent_to)
            if send:
                rec.status = "processing"  # nobody can send it a second time meanwhile
                rec.sent_at = utcnow()
                rec.sent_to = f"{bank['name']} ••••{account_number[-4:]}"[:120]
                rec.provider_note = None  # it has the account now
                AuditLog.add(
                    s,
                    actor_id=actor.uid,
                    actor_roles=actor.audit_roles(),
                    action="refund.sent_to_account",
                    resource_type="refund",
                    resource_id=rec.id,
                    details={
                        "order_id": rec.order_id,
                        "amount_kobo": rec.amount_kobo,
                        "account": rec.sent_to,
                    },
                )
            else:
                await self._call_off(s, paid, rec)
        if not send:
            await self.relay.relay_pending()
            return await self._refund_now(refund_id)
        try:
            result = await provider.refund_to_account(
                known, account_number=account_number, bank_id=str(bank.get("id") or bank["code"])
            )
        except ProviderOutcomeUnknown as exc:
            await self._note(refund_id, f"no answer from the payment provider: {exc.message}")
            return await self._refund_now(refund_id)  # the provider is asked about it later on
        except PaymentProviderError as exc:
            async with self.db.transaction() as s:
                rec = await locked(s, RefundRecord, refund_id)
                if rec is not None and rec.status == "processing":
                    rec.status = "needs_attention"
                    rec.sent_at, rec.sent_to = before
                    rec.provider_note = f"provider error: {exc.message}"[:1000]
            raise ValidationFailed(
                "The bank did not take that account. Check the number and the bank, and try again",
                details={"field": "account_number"},
            ) from exc
        log_event(logger, "refund sent to an account", refund_id=refund_id, name_given=bool(account_name))
        await self._stands(refund_id, result.status, at_once=True)
        return await self._refund_now(refund_id)

    async def resume_refunds(self) -> int:
        """Refunds that stopped on the way (used by the sweep; safe to repeat). One that was approved but never
        paid out (the server stopped in between) is paid out now; one the provider has had for over an hour is
        asked about once an hour, in case its message never reached us. A round ends in time also when the provider
        does not answer; those asked longest ago come first, so all get their turn."""
        now, until = utcnow(), time.monotonic() + REFUNDS_ROUND
        async with self.db.session() as s:
            approved = list(
                (
                    await s.execute(
                        select(RefundRecord.id)
                        .where(
                            RefundRecord.status == "approved",
                            RefundRecord.decided_at < now - RESUME_REFUNDS_AFTER,
                        )
                        .order_by(RefundRecord.decided_at)
                        .limit(100)
                    )
                ).scalars()
            )
            sent_at = func.coalesce(RefundRecord.sent_at, RefundRecord.decided_at)
            due = now - ASK_ABOUT_REFUNDS_AFTER
            waiting = list(
                (
                    await s.execute(
                        select(RefundRecord)
                        .where(
                            RefundRecord.status.in_(SENT_REFUNDS),
                            sent_at < due,
                            or_(RefundRecord.asked_at.is_(None), RefundRecord.asked_at < due),
                        )
                        .order_by(func.coalesce(RefundRecord.asked_at, sent_at))
                        .limit(100)
                    )
                ).scalars()
            )
        moved = 0
        for refund_id in approved:
            if time.monotonic() > until:
                break
            try:
                await self.process_refund(refund_id)
                moved += 1
            except Exception:
                logger.exception("refund not resumed", extra={"extra_fields": {"refund_id": refund_id}})
        for rec in waiting:
            if time.monotonic() > until:
                break
            try:
                async with self.db.transaction() as s:
                    await s.execute(
                        update(RefundRecord).where(RefundRecord.id == rec.id).values(asked_at=utcnow())
                    )
                asked, result = utcnow(), await self._ask_about(rec)
                if result is not None:
                    moved += await self._stands(
                        rec.id, result.status, number=result.provider_refund_id, asked=asked
                    )
            except Exception:
                logger.exception("refund not checked", extra={"extra_fields": {"refund_id": rec.id}})
        return moved

    async def look_at_refund(self, refund_id: str) -> bool:
        """Ask the provider how a refund stands, and go on from there. Whether that is news."""
        async with self.db.session() as s:
            rec = await s.get(RefundRecord, refund_id)
        if rec is None or rec.status not in (*SENT_REFUNDS, "failed"):
            return False
        asked, result = utcnow(), await self._attempts_say(rec)
        if result is None:
            return False
        return await self._stands(rec.id, result.status, number=result.provider_refund_id, asked=asked)

    async def _stands(
        self,
        refund_id: str,
        status: RefundStatus,
        note: str | None = None,
        *,
        number: str | None = None,
        given: bool = False,
        at_once: bool = False,
        asked: datetime | None = None,
    ) -> bool:
        """The only place where a refund that was sent goes on: it stands as the provider says. Made, still going on
        (`pending`), `failed`, or stopped until the customer names a bank account (`needs_attention`: a bank transfer does
        not always tell which account the money came from). Whether that is news. `number`: what the provider calls it,
        `given`: by finance, for one that has another. `at_once`: its answer when we sent it. A message can have been
        faster, and is newer. `asked`: when we asked, for the answer to a question."""
        async with self.db.transaction() as s:
            rec = await locked(s, RefundRecord, refund_id)
            if rec is None:
                return False
            payment = await locked(s, PaymentRecord, rec.payment_id)
            assert payment is not None
            if status != "processed" and _about_an_earlier_attempt(rec, number, asked):
                return False
            sent = rec.status in (*SENT_REFUNDS, "failed")
            before = [*(rec.former_numbers or ()), *filter(None, [rec.provider_refund_id])]
            if number is not None and number not in before:
                # Two refunds of the same payment can be of the same amount: a number that was looked up a moment ago is not
                # for one that has its own by now, and not a second one's either.
                if (rec.provider_refund_id and not given) or number in await self._numbers_taken(s, payment):
                    return False
            if (
                number is not None
                and number != rec.provider_refund_id
                and (sent or not rec.provider_refund_id)
            ):
                rec.former_numbers = [n for n in before if n != number] or None
                rec.provider_refund_id = number
            new = {"processed": "succeeded", "pending": "processing"}.get(status, status)
            if not sent or rec.status == new or (at_once and rec.status != "processing"):
                return False
            if new == "succeeded":
                await self._complete(s, rec)
            elif new in REFUND_EVENTS and not await self._fits(s, rec, payment):
                await self._call_off(s, payment, rec)  # their bank took the money while this was on its way
            else:
                rec.status = new
                rec.provider_note = (note or REFUND_STANDS[new])[:1000]
                if new in REFUND_EVENTS:
                    rec.stopped_at = utcnow()
                    await self._news(s, REFUND_EVENTS[new], rec)
        await self.relay.relay_pending()
        return True

    async def _note(self, refund_id: str, provider_note: str) -> None:
        async with self.db.transaction() as s:
            rec = await locked(s, RefundRecord, refund_id)
            assert rec is not None
            rec.provider_note = provider_note[:1000]

    async def _refund_now(self, refund_id: str) -> dict[str, Any]:
        async with self.db.session() as s:
            rec = await s.get(RefundRecord, refund_id)
            assert rec is not None
            return refund_view(rec)

    async def process_refund(self, refund_id: str) -> dict[str, Any]:
        """Send a refund that was agreed to. Every refund goes out here, once: under the locks of the refund and of its
        payment, and only while the payment still has the money."""
        async with self.db.transaction() as s:
            rec = await locked(s, RefundRecord, refund_id)
            if rec is None:
                raise NotFound("Refund not found")
            if rec.status != "approved":
                return refund_view(rec)
            payment = await locked(s, PaymentRecord, rec.payment_id)
            assert payment is not None
            send = await self._fits(s, rec, payment)
            if send:
                rec.status = "processing"
                rec.sent_at = utcnow()
            else:
                await self._call_off(s, payment, rec)
            provider_name, amount = payment.provider, rec.amount_kobo
            reference, transaction_id = await self._at_provider(s, payment)
        if not send:
            await self.relay.relay_pending()
            return await self._refund_now(refund_id)
        try:
            result = await self.provider(provider_name).refund(
                reference=reference, provider_transaction_id=transaction_id, amount_kobo=amount
            )
        except ProviderOutcomeUnknown as exc:
            # Sent, but no answer (a timeout, a dropped connection): the provider may have made the refund. It
            # stays `processing`, holding its amount, until the provider says how it stands.
            log_event(logger, "refund sent, no answer from the provider", logging.ERROR, refund_id=refund_id)
            await self._note(refund_id, f"no answer from the payment provider: {exc.message}")
        except (PaymentProviderError, ValidationFailed) as exc:  # refused, or paid in a way we no longer have
            await self._stands(refund_id, "failed", f"provider error: {exc.message}", at_once=True)
        else:  # `pending`: still with the provider, whose message completes it
            await self._stands(refund_id, result.status, number=result.provider_refund_id, at_once=True)
        return await self._refund_now(refund_id)

    async def _complete(self, s: AsyncSession, rec: RefundRecord) -> None:
        """The customer has the money back: it goes on the books, and the order moves on. A refund that is with the provider
        can't be stopped any more, and a bank does not ask what we gave back: the two together can be more than was paid."""
        payment = await locked(s, PaymentRecord, rec.payment_id)
        assert payment is not None
        order = await self.repos.orders.get(rec.order_id) if rec.order_id else None
        there = min(rec.amount_kobo, payment.amount_kobo - payment.refunded_kobo)
        taken_from = await self._taken_from(s, rec, payment, order, rec.amount_kobo - there)
        rec.status = "succeeded"
        rec.completed_at = utcnow()
        if (rec.provider_note or "").startswith(ON_ITS_WAY):
            rec.provider_note = None
        payment.refunded_kobo += there
        payment.updated_at = utcnow()
        what = f"order {order.short_code}" if order else f"payment {payment.reference}"
        await self.ledger.post(
            s,
            kind="refund",
            idempotency_key=f"refund:{rec.id}",
            postings=taken_from,
            created_by="payments",
            reference=payment.reference,
            order_id=rec.order_id,
            description=f"Refund for {what}",
            metadata={"refund_id": rec.id, "reason_code": rec.reason_code, "parts": rec.parts},
        )
        await self._news(s, "refund.succeeded", rec)
        if rec.amount_kobo > there:
            made = [r for r in (await self._refunds_of(s, [payment]))[payment.id] if r.status == "succeeded"]
            add_outbox_event(
                s,
                "refund.doubled",
                {
                    "refund_id": rec.id,
                    "order_id": rec.order_id,
                    "reference": payment.reference,
                    "amount_kobo": rec.amount_kobo - there,
                    "provider_refund_ids": [r.provider_refund_id for r in made if r.provider_refund_id],
                },
            )

    async def _taken_from(
        self,
        s: AsyncSession,
        rec: RefundRecord,
        payment: PaymentRecord,
        order: Order | None,
        twice_kobo: int,
    ) -> list[postings.Posting]:
        """Which accounts a refund comes out of. `twice_kobo` of it was not there any more."""
        if payment.purpose == "plus":
            booked = await self.ledger.credited(s, f"payment:{payment.id}:captured")
            if "revenue:plus" in booked:  # else it did not fit, and was never earned
                return postings.plus_taken_back(
                    payment.provider,
                    rec.amount_kobo,
                    before_kobo=payment.refunded_kobo,
                    paid_kobo=payment.amount_kobo,
                    vat_kobo=booked.get("liability:vat", 0),
                    twice_kobo=twice_kobo,
                )
        parts, beyond = rec.parts, 0
        if parts is not None and order is not None and rec.stage == "after_completion":
            if rec.reason_code == "chargeback":
                # A bank takes back what was paid, also what we still owed the customer for something that was sold out.
                beyond = rec.amount_kobo - twice_kobo - sum(parts.values())
            else:
                # As it was agreed, also when the shop has to bear it. But VAT and our fee can't go back a second time.
                left, agreed = left_of(order, await self._taken(s, order, made=True)), sum(parts.values())
                service, vat = (
                    min(parts.get("service", 0), left["service"]),
                    min(parts.get("vat", 0), left["vat"]),
                )
                parts = {**parts, "service": service, "vat": vat}
                twice_kobo = agreed - sum(parts.values())
        return postings.refund_issued(
            provider=payment.provider,
            amount_kobo=rec.amount_kobo,
            stage=rec.stage,  # type: ignore[arg-type]
            liability=rec.liability,  # type: ignore[arg-type]
            restaurant_id=order.restaurant_id if order else "unknown",
            parts=parts,
            beyond_kobo=beyond,
            twice_kobo=twice_kobo,
            order=order,
        )

    async def _apply_refund_webhook(
        self, provider: str, event_type: str, data: dict[str, Any], *, again: bool = False
    ) -> None:
        """A message about a refund names the payment and the amount. It does not say which attempt it is about, or which of
        two refunds, or that a bank took the money, and it can come late. So the provider is asked, and what it says counts.
        `again`: word for word this came before. It can be about a second refund of the same amount, or be sent twice."""
        said = REFUND_SAYS.get(event_type, "pending")
        found, named = await self._refunds_for_event(provider, data, said)
        explained, undecided = False, []
        for rec in found:
            asked, answer = utcnow(), await self._heard(rec, self._ask_about(rec))
            if answer is None or (answer.status == "pending" and said != "pending"):
                undecided.append(rec)  # the provider's pages are not as far as its message
                continue
            await self._stands(rec.id, answer.status, number=answer.provider_refund_id, asked=asked)
            explained |= answer.status == said
        if explained or again or said == "pending":  # "we are working on it" changes nothing by itself
            return
        # The message is signed: when nothing else can be meant, it is believed. Only of one that the provider had refused it
        # has to say itself that it was made after all.
        for rec in undecided:
            if named or (rec.status in SENT_REFUNDS and not await self._something_else(rec, said)):
                await self._stands(rec.id, said)
                return
        await self._unmatched_refund(provider, event_type, data)

    @staticmethod
    async def _heard(rec: RefundRecord, answer: Awaitable[RefundResult | None]) -> RefundResult | None:
        """What the provider answers about a refund of ours; None when that settles nothing."""
        try:
            return await answer
        except ValidationFailed:  # it has something else under this number: the daily check tells our team
            logger.exception("refund does not match", extra={"extra_fields": {"refund_id": rec.id}})
            return None
        except PaymentProviderError as exc:
            if not has_none(exc):
                raise  # it could not be asked: it sends its message again, and then it is
            return None

    async def _something_else(self, rec: RefundRecord, said: RefundStatus) -> bool:
        """The message can be about something else of the same charge and amount that went this way."""
        async with self.db.session() as s:
            payment = await s.get(PaymentRecord, rec.payment_id)
            assert payment is not None
            reference, _ = await self._at_provider(s, payment)
            # The bank's money can be there before we hear that it has decided.
            bank = await self._disputed(s, reference)
            same = await s.scalar(
                select(func.count())
                .select_from(RefundRecord)
                .join(PaymentRecord, PaymentRecord.id == RefundRecord.payment_id)
                .where(
                    _same_charge(payment),
                    RefundRecord.amount_kobo == rec.amount_kobo,
                    RefundRecord.id != rec.id,
                    RefundRecord.status == said,
                )
            )
        if said == "processed":  # an attempt at this one that was made after all is this refund, and no other
            return bank or await self._is_on_the_books(reference, rec.amount_kobo)
        for number in rec.former_numbers or ():
            before = await self._heard(rec, self._look_up(rec, number))
            if before is not None and before.status == said:
                return True
        return bool(same)

    @staticmethod
    async def _disputed(s: AsyncSession, reference: str) -> bool:
        """A customer's bank wants this payment back, and nobody has decided yet."""
        rows = await s.execute(
            select(PaymentEvent.event_type, PaymentEvent.payload)
            .join(PaymentRecord, PaymentRecord.id == PaymentEvent.payment_id)
            .where(PaymentRecord.reference == reference, PaymentEvent.event_type.contains("dispute"))
        )
        told = [(str(payload.get("id")), kind.endswith("resolve")) for kind, payload in rows]
        return not {which for which, _ in told} <= {which for which, over in told if over}

    async def _unmatched_refund(self, provider: str, event_type: str, data: dict[str, Any]) -> None:
        reference = data.get("transaction_reference") or data.get("reference")
        log_event(
            logger, "refund event matches no refund", logging.WARNING, event=event_type, reference=reference
        )
        amount = _whole(data.get("amount"))
        if event_type != "refund.processed" or await self._is_on_the_books(reference, amount):
            return
        async with self.db.transaction() as s:
            if await self._disputed(s, str(reference)):
                return  # the bank's money goes on the books when the dispute ends, and the nightly check looks as well
            payment = await s.scalar(select(PaymentRecord).where(PaymentRecord.reference == str(reference)))
            add_outbox_event(
                s,
                "refund.unmatched",
                {
                    "provider": provider,
                    "reference": reference,
                    "amount_kobo": amount,
                    "flagged": payment is not None and payment.status == "flagged",
                    "payment_purpose": payment.purpose if payment else None,
                },
            )
        await self.relay.relay_pending()

    async def _is_on_the_books(self, reference: Any, amount: int | None) -> bool:
        """An event that came again, or the money of a dispute: that refund was put on the books before."""
        if not reference or amount is None:
            return False
        basket = aliased(PaymentRecord)
        baskets = select(basket.id).where(basket.reference == str(reference), basket.purpose == "basket")
        async with self.db.session() as s:
            rows = (
                await s.scalars(
                    select(RefundRecord)
                    .join(PaymentRecord, PaymentRecord.id == RefundRecord.payment_id)
                    .where(
                        or_(PaymentRecord.reference == str(reference), PaymentRecord.parent_id.in_(baskets)),
                        RefundRecord.status == "succeeded",
                    )
                )
            ).all()
        ours = [r.amount_kobo for r in rows if r.reason_code != "chargeback"]
        return amount in ours or any(amount == _sum_of(taken) for taken in by_dispute(rows))

    async def _apply_dispute(self, event: WebhookEvent) -> str | None:
        """A customer asked their bank for the money back. Our team has to answer the bank in time, also about a payment that
        is not on our books. When the customer gets the money, it is on our books like a refund, although nobody here made
        it. Gives the payment that it is about."""
        data = event.data
        amount = _whole(data.get("refund_amount"))
        given = (
            event.event_type == "dispute.closed"
            and str(data.get("resolution") or "").lower() in GIVEN_TO_THE_CUSTOMER
        )
        async with self.db.transaction() as s:
            payment = await s.scalar(
                select(PaymentRecord).where(PaymentRecord.reference == str(event.reference))
            )
            ours: dict[str, Any] = {
                "payment_id": None,
                "order_id": None,
                "customer_id": None,
                "payment_purpose": None,
            }
            if payment is None:
                log_event(
                    logger, "dispute about an unknown payment", logging.ERROR, reference=event.reference
                )
            else:
                amount = amount or payment.received_kobo or payment.amount_kobo
                ours = {
                    "payment_id": payment.id,
                    "order_id": payment.order_id or next(iter(_covered(payment.covers)), None),
                    "customer_id": payment.customer_id,
                    "payment_purpose": payment.purpose,
                }
                if given:
                    await self._charge_back(s, payment, amount, str(data.get("id") or event.reference))
            add_outbox_event(
                s,
                "payment.disputed",
                {
                    **ours,
                    "reference": str(event.reference),
                    "amount_kobo": amount,
                    "state": event.event_type.removeprefix("dispute."),
                    "category": data.get("category"),
                    "answer_by": data.get("dueAt") or data.get("due_at"),
                    "resolution": data.get("resolution"),
                    "taken_back": given,
                },
            )
        await self.relay.relay_pending()
        return ours["payment_id"]

    async def _charge_back(
        self, s: AsyncSession, payment: PaymentRecord, amount_kobo: int, dispute: str
    ) -> None:
        """The bank took this much of a payment back. All of it is written down and booked in one step, so that nothing can send
        it to the customer a second time: a refund that was to be paid out of that money is called off."""
        if payment.status == "flagged":
            return await self._charge_back_flagged(s, payment.id, amount_kobo, dispute)
        if payment.status != "succeeded":
            log_event(
                logger, "a bank took an unpaid payment back", logging.ERROR, reference=payment.reference
            )
            add_outbox_event(
                s,
                "refund.unmatched",
                {"reference": payment.reference, "amount_kobo": amount_kobo, "by": "the customer's bank"},
            )
            return
        charged = [payment.id]
        if payment.purpose == "basket":
            # Each order of a cart has its part of the payment. One that did not fit was never divided.
            parts = await s.scalars(
                select(PaymentRecord.id)
                .where(PaymentRecord.parent_id == payment.id)
                .order_by(PaymentRecord.created_at, PaymentRecord.id)
            )
            charged = list(parts) or charged
        # Locked in the same order as everywhere: the refunds first, then their payments. Also one that is with the provider,
        # who can say in this moment that it failed.
        not_over = list(
            await s.scalars(
                select(RefundRecord)
                .where(RefundRecord.payment_id.in_(charged), RefundRecord.status.in_(HELD_REFUNDS))
                .order_by(RefundRecord.created_at, RefundRecord.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        if payment.purpose == "group_share":
            # Which part of the order goes back depends on what goes back of the friends' payments: one after the other.
            await s.execute(self._paid(payment.order_id, None))
        payments = [p for pid in charged if (p := await locked(s, PaymentRecord, pid)) is not None]
        keys = {p.id: f"dispute:{dispute}:{p.id}" for p in payments}
        said = select(RefundRecord.id).where(RefundRecord.idempotency_key.in_(list(keys.values()))).limit(1)
        if await s.scalar(said):
            return  # said twice
        ours = await self._refunds_of(s, payments)
        away = {pid: _sum_of(r for r in rows if r.status == "processing") for pid, rows in ours.items()}
        takes = _divided(amount_kobo, payments, away)
        waiting = [r for r in not_over if r.status in ("approved", "needs_attention", "failed")]
        for each in payments:
            if takes[each.id]:
                theirs = [r for r in waiting if r.payment_id == each.id]
                await self._take_back(s, each, takes[each.id], keys[each.id], waiting=theirs)

    async def _take_back(
        self,
        s: AsyncSession,
        payment: PaymentRecord,
        kobo: int,
        key: str,
        *,
        waiting: Sequence[RefundRecord] = (),
        fits: bool = True,
    ) -> None:
        """What a bank took of one payment, which is locked, and so are its refunds that are still to go out (`waiting`). `fits`:
        it was what we had asked for, so it can have paid for the order that it names."""
        # Read once the payment is locked: whether the order is settled decides where the money comes from.
        order = await self.repos.orders.get(payment.order_id) if payment.order_id and fits else None
        now = utcnow()
        rec = RefundRecord(
            id=new_id(),
            payment_id=payment.id,
            order_id=payment.order_id if fits else None,
            amount_kobo=kobo,
            reason=IN_WORDS["chargeback"],
            reason_code="chargeback",
            liability="platform",
            stage="before_completion",
            status="processing",
            requested_by="provider",
            decided_by="provider",
            decided_at=now,
            sent_at=now,
            idempotency_key=key,
        )
        s.add(rec)
        await s.flush()
        gone = []
        for refund in waiting:
            if not await self._fits(s, refund, payment):
                refund.status = "called_off"  # at once: the next one may fit without it
                gone.append(refund)
        await self._call_off(s, payment, *gone)
        if order is not None:
            shares, rows = await self._shares(order), (await self._refunds_of(s, [payment]))[payment.id]
            after = _standing(payment, order, shares, rows, made=True)
            if after.price > 0:  # else the order is paid with another payment
                before = _standing(payment, order, shares, rows, made=True, but=rec)
                left = left_of(order, await self._taken(s, order, made=True))
                there = payment.amount_kobo - payment.refunded_kobo
                rec.parts = spread(min(kobo, there, after.off - before.off, sum(left.values())), left)
                rec.stage = stage_of(order)
        await self._complete(s, rec)

    async def _charge_back_flagged(
        self, s: AsyncSession, payment_id: str, amount_kobo: int, dispute: str
    ) -> None:
        """A bank takes money back that was not what we had asked for, before finance decided about it. It never paid for
        anything: it goes on the books with what had arrived, and what the bank left waits for finance."""
        payment = await locked(s, PaymentRecord, payment_id)
        assert payment is not None
        if payment.status != "flagged":  # finance was faster
            return await self._charge_back(s, payment, amount_kobo, dispute)
        arrived = payment.received_kobo or payment.amount_kobo
        AuditLog.add(
            s,
            actor_id="system",
            actor_roles=["system"],
            action="payment.charged_back",
            resource_type="payment",
            resource_id=payment.id,
            details={"order_id": payment.order_id, "received_kobo": arrived, "taken_kobo": amount_kobo},
        )
        await self._keep_what_came(s, payment, arrived, source="dispute")
        await self._take_back(s, payment, amount_kobo, f"dispute:{dispute}:{payment.id}", fits=False)
        if left := await self._refundable(s, payment):
            await self._add_refund(
                s,
                Wanted(
                    order_id=payment.order_id,
                    reason=IN_WORDS["payment_mismatch"],
                    liability="platform",
                    stage="before_completion",
                    requested_by="system",
                    reason_code="payment_mismatch",
                ),
                left,
                f"payment:{payment.id}:given-back",
                approved=False,
                payment_id=payment.id,
            )

    async def _keep_what_came(
        self, s: AsyncSession, row: PaymentRecord, arrived: int, *, source: str
    ) -> None:
        """A payment that is not what we asked for is on the books with what really arrived, until that goes back. Of a split
        one we keep our part as always, and the business has the rest of what arrived."""
        if row.split_amount_kobo:
            row.split_amount_kobo = max(row.split_amount_kobo - (row.amount_kobo - arrived), 0)
        row.status, row.amount_kobo, row.updated_at = "succeeded", arrived, utcnow()
        await self.ledger.post(
            s,
            kind="payment_captured",
            idempotency_key=f"payment:{row.id}:captured",
            postings=postings.payment_captured(row.provider, arrived),
            created_by=f"payments:{source}",
            reference=row.reference,
            order_id=row.order_id,
            description=f"Payment {row.reference} does not fit, and goes back",
        )
        await self._split_settled(s, row, source=source)  # the business owes its share back

    # ============================================================================ payments that do not fit
    async def resolve_flagged(
        self, principal: Principal, payment_id: str, *, action: Literal["accept", "refund"], note: str
    ) -> dict[str, Any]:
        """Finance decides about a payment that is not what we asked for. Exactly the right amount can be taken as paid;
        anything else goes back, as much as really arrived. The provider is asked again for how much that is."""
        require(principal, Permission.REFUNDS_APPROVE)
        note = note.strip()
        if len(note) < 5:
            raise ValidationFailed("Say what you found out about this payment", details={"field": "note"})
        async with self.db.session() as s:
            rec = await s.get(PaymentRecord, payment_id)
        if rec is None:
            raise NotFound("Payment not found")
        if rec.status != "flagged":
            raise ValidationFailed("This payment does not wait for a decision any more")
        result = await self.provider(rec.provider).verify(rec.reference)
        arrived = result.amount_kobo
        gone = result.status == "reversed"  # somebody gave it back on the provider's own pages
        if gone and action == "accept":
            raise StillRunning(f"This payment {WENT_BACK}. Choose to give it back: nothing is sent again")
        if not gone and (result.status != "success" or arrived <= 0):
            raise StillRunning(
                "The payment provider has no money for this payment, so there is nothing to decide"
            )
        if action == "accept" and (arrived != rec.amount_kobo or result.currency != rec.currency):
            raise ValidationFailed(
                f"{format_naira(arrived)} arrived, and {format_naira(rec.amount_kobo)} was to be paid. Give it back: "
                "the customer can pay again"
            )
        if action == "accept" and rec.purpose not in get_args(Purpose):
            raise ValidationFailed("We don't know what this payment is for. Give it back")
        async with self.db.transaction() as s:
            row = await locked(s, PaymentRecord, payment_id)
            if row is None or row.status != "flagged":
                raise ValidationFailed("Somebody else has just decided about this payment")
            row.paid_at = result.paid_at or utcnow()
            row.provider_transaction_id = result.provider_transaction_id
            row.channel = result.channel
            row.received_kobo = arrived
            AuditLog.add(
                s,
                actor_id=principal.uid,
                actor_roles=principal.audit_roles(),
                action="payment.accepted" if action == "accept" else "payment.given_back",
                resource_type="payment",
                resource_id=row.id,
                details={"order_id": row.order_id, "received_kobo": arrived, "note": note[:300]},
            )
            refund = None
            if gone:  # it came and went, and never was on our books
                row.status, row.failure_reason, row.updated_at = "failed", f"It {WENT_BACK}", utcnow()
            elif action == "accept":
                await self._captured(s, row, source="finance")
            else:
                await self._keep_what_came(s, row, arrived, source="finance")
                refund = await self._add_refund(
                    s,
                    Wanted(
                        order_id=row.order_id,
                        reason=note,
                        liability="platform",
                        stage="before_completion",
                        requested_by=principal.uid,
                        requested_by_name=principal.name,
                        reason_code="payment_mismatch",
                    ),
                    arrived,
                    f"payment:{row.id}:given-back",
                    approved=True,
                    payment_id=row.id,
                )
            view = payment_view(row)
        await self.relay.relay_pending()
        if refund is not None:
            await self.process_refund(refund.id)
            async with self.db.session() as s:
                view = payment_view(await s.get(PaymentRecord, payment_id))  # type: ignore[arg-type]
        return view

    async def _refunds_for_event(
        self, provider: str, data: dict[str, Any], said: RefundStatus
    ) -> tuple[list[RefundRecord], bool]:
        """The refunds a provider's message can be about, the oldest first. Paystack's messages name the payment
        (`transaction_reference`) and the amount, not the refund: those of that payment and amount that are with the
        provider, or that our books call failed when the message says that the money did go back. An `id` (other providers,
        older payloads) says which one it is, and then the second value is true."""
        statuses = (*SENT_REFUNDS, "failed") if said == "processed" else SENT_REFUNDS
        async with self.db.session() as s:
            if data.get("id") is not None:
                rec = await s.scalar(
                    select(RefundRecord)
                    .join(PaymentRecord, PaymentRecord.id == RefundRecord.payment_id)
                    .where(
                        PaymentRecord.provider == provider,
                        RefundRecord.provider_refund_id == str(data["id"]),
                    )
                )
                if rec is not None:
                    return ([rec] if rec.status in statuses else []), True
            reference = data.get("transaction_reference") or data.get("reference")
            amount = _whole(data.get("amount"))
            if not reference or amount is None:
                return [], False
            basket = aliased(PaymentRecord)
            baskets = select(basket.id).where(basket.reference == str(reference), basket.purpose == "basket")
            rows = (
                await s.scalars(
                    select(RefundRecord)
                    .join(PaymentRecord, PaymentRecord.id == RefundRecord.payment_id)
                    .where(
                        or_(PaymentRecord.reference == str(reference), PaymentRecord.parent_id.in_(baskets)),
                        RefundRecord.status.in_(statuses),
                        RefundRecord.amount_kobo == amount,
                    )
                    .order_by(RefundRecord.created_at)
                )
            ).all()
        with_provider = [r for r in rows if r.status in SENT_REFUNDS]
        return with_provider or list(rows)[:1], False

    async def refund(self, refund_id: str) -> dict[str, Any]:
        async with self.db.session() as s:
            rec = await s.get(RefundRecord, refund_id)
            if rec is None:
                raise NotFound("Refund not found")
            return refund_view(rec)

    async def refunds_for(self, order_id: str, payer: str) -> list[dict[str, Any]]:
        """The refunds of an order that go back to this person, with how they had paid."""
        async with self.db.session() as s:
            rows = await s.execute(
                select(RefundRecord, PaymentRecord.channel)
                .join(PaymentRecord, PaymentRecord.id == RefundRecord.payment_id)
                .where(RefundRecord.order_id == order_id, PaymentRecord.customer_id == payer)
                .order_by(RefundRecord.created_at)
            )
            return [{**refund_view(rec), "channel": channel} for rec, channel in rows]

    async def refunds_of(self, order: Order) -> list[dict[str, Any]]:
        """All refunds of an order, for our team."""
        async with self.db.session() as s:
            rows = await s.scalars(
                select(RefundRecord)
                .where(RefundRecord.order_id == order.id)
                .order_by(RefundRecord.created_at, RefundRecord.id)
            )
            return [refund_of(rec, order) for rec in rows]

    async def _about(self, order_ids: Iterable[str | None]) -> dict[str, Order]:
        return await self.repos.orders.get_many(list(dict.fromkeys(i for i in order_ids if i)))

    async def codes_of(self, order_ids: Iterable[str | None]) -> dict[str, str]:
        """What everybody calls these orders."""
        return {i: order.short_code for i, order in (await self._about(order_ids)).items()}

    async def orders_paid_with(self, reference: str) -> list[str]:
        """The orders that this payment was for: a mixed cart has several, Plus has none."""
        async with self.db.session() as s:
            payment = await s.scalar(
                select(PaymentRecord).where(PaymentRecord.reference.in_({reference, reference.upper()}))
            )
        return _paid_for(payment)[:30] if payment else []

    async def refunds_to(self, payer: str, limit: int | None = None) -> list[dict[str, Any]]:
        """The refunds to somebody, the latest first, with how they had paid."""
        async with self.db.session() as s:
            rows = await s.execute(
                select(RefundRecord, PaymentRecord.channel)
                .join(PaymentRecord, PaymentRecord.id == RefundRecord.payment_id)
                .where(PaymentRecord.customer_id == payer)
                .order_by(RefundRecord.created_at.desc())
                .limit(limit)
            )
            return [{**refund_view(rec), "channel": channel} for rec, channel in rows]

    async def forget(self, payer: str, clean: Callable[[str], str]) -> None:
        """Somebody deleted their account: what was written about their refunds loses them. The amounts, the dates and who
        decided stay."""
        async with self.db.transaction() as s:
            rows = await s.scalars(
                select(RefundRecord)
                .join(PaymentRecord, PaymentRecord.id == RefundRecord.payment_id)
                .where(PaymentRecord.customer_id == payer)
                .with_for_update(of=RefundRecord)
            )
            for refund in rows:
                label = IN_WORDS.get(refund.reason_code or "", "Refund")  # type: ignore[call-overload]
                refund.reason = label if refund.requested_by == "customer" else clean(refund.reason)
                refund.decision_note = clean(refund.decision_note) if refund.decision_note else None
                refund.provider_note = clean(refund.provider_note) if refund.provider_note else None

    async def last_plus_payment(self, payer: str, since: datetime) -> PaymentRecord | None:
        """Their newest payment for a membership that has come in since then, unless it went back."""
        async with self.db.session() as s:
            return await s.scalar(
                select(PaymentRecord)
                .where(
                    PaymentRecord.customer_id == payer,
                    PaymentRecord.purpose == "plus",
                    PaymentRecord.status == "succeeded",
                    PaymentRecord.refunded_kobo == 0,
                    PaymentRecord.updated_at > since,
                )
                .order_by(PaymentRecord.updated_at.desc())
                .limit(1)
            )

    async def checkout_open(self, payer: str, since: datetime) -> bool:
        """Whether somebody opened a payment page lately that may still bring money, also for an order that was called off."""
        async with self.db.session() as s:
            found = await s.scalar(
                select(PaymentRecord.id)
                .where(
                    PaymentRecord.customer_id == payer,
                    PaymentRecord.status.in_(MAY_STILL_BE_PAID),
                    PaymentRecord.authorization_url.is_not(None),
                    PaymentRecord.created_at > since,
                )
                .limit(1)
            )
        return found is not None

    async def refunds_of_tickets(self, ticket_ids: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
        """The refunds that support tickets led to, with who had paid and how."""
        found: dict[str, list[dict[str, Any]]] = {}
        if not ticket_ids:
            return found
        async with self.db.session() as s:
            rows = await s.execute(
                select(RefundRecord, PaymentRecord.channel, PaymentRecord.customer_id)
                .join(PaymentRecord, PaymentRecord.id == RefundRecord.payment_id)
                .where(RefundRecord.ticket_id.in_(list(ticket_ids)))
                .order_by(RefundRecord.created_at)
            )
            for rec, channel, payer in rows:
                view = {**refund_view(rec), "channel": channel, "payer": payer}
                found.setdefault(str(rec.ticket_id), []).append(view)
        return found

    async def charged_to_shops(self, order_ids: Sequence[str]) -> set[str]:
        """Which of these orders the shop had to give money back for, after the customer had them. Asked for is not enough:
        finance has agreed to it."""
        found: set[str] = set()
        async with self.db.session() as s:
            for at in range(0, len(order_ids), 500):
                rows = await s.scalars(
                    select(RefundRecord.order_id)
                    .where(
                        RefundRecord.order_id.in_(list(order_ids[at : at + 500])),
                        RefundRecord.liability == "restaurant",
                        RefundRecord.stage == "after_completion",
                        RefundRecord.status.not_in(("requested", *ENDED_REFUNDS)),
                    )
                    .distinct()
                )
                found |= {str(order_id) for order_id in rows}
        return found

    async def earned_by_shop(self, restaurant_id: str, order_ids: Sequence[str]) -> int:
        """What a shop earned on these orders, as our books have it: also less what it gave back."""
        async with self.db.session() as s:
            return await self.ledger.earned_on(s, f"liability:restaurant:{restaurant_id}", order_ids)

    async def earned_by_rider(self, rider_id: str, jobs: Sequence[Order]) -> dict[str, int]:
        """What each of these jobs brought the rider, as our books have it now."""
        orders, rides = [o.id for o in jobs if not o.is_leg], [o.id for o in jobs if o.is_leg]
        async with self.db.session() as s:
            earned = await self.ledger.earned_each(s, postings.rider_account(rider_id), orders, rides)
        return {o.id: earned.get(o.id, 0) for o in jobs}

    async def is_payer(self, uid: str, reference: str) -> bool:
        async with self.db.session() as s:
            found = await s.scalar(
                select(PaymentRecord.id)
                .where(PaymentRecord.reference == reference, PaymentRecord.customer_id == uid)
                .limit(1)
            )
        return found is not None

    async def paid_for(self, order_id: str, payer: str) -> bool:
        async with self.db.session() as s:
            found = await s.scalar(
                select(PaymentRecord.id)
                .where(
                    PaymentRecord.order_id == order_id,
                    PaymentRecord.customer_id == payer,
                    PaymentRecord.status == "succeeded",
                )
                .limit(1)
            )
        return found is not None

    async def list_refunds(
        self, principal: Principal, status: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        require(principal, Permission.REFUNDS_REQUEST)
        if status and status not in ("succeeded", *ENDED_REFUNDS):
            limit = 500  # somebody waits for each of these
        stmt = select(RefundRecord).order_by(RefundRecord.created_at.desc()).limit(min(limit, 500))
        if status:
            stmt = stmt.where(RefundRecord.status == status)
        # What else goes back for the same order: whoever agrees to one has to see that.
        same: dict[str, list[RefundRecord]] = {}
        async with self.db.session() as s:
            rows = list(await s.scalars(stmt))
            for rec in await s.scalars(
                select(RefundRecord)
                .where(
                    RefundRecord.order_id.in_({r.order_id for r in rows if r.order_id}),
                    RefundRecord.status.not_in(ENDED_REFUNDS),
                )
                .order_by(RefundRecord.created_at, RefundRecord.id)
            ):
                same.setdefault(str(rec.order_id), []).append(rec)
        orders = await self._about(r.order_id for r in rows)
        found = []
        for rec in rows:
            order = orders.get(rec.order_id or "")
            others = [refund_of(r, order) for r in same.get(rec.order_id or "", ()) if r.id != rec.id]
            found.append(
                {**refund_of(rec, order), "others": [{key: r[key] for key in ANOTHER} for r in others]}
            )
        return found

    async def list_payments(
        self, principal: Principal, status: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        require(principal, Permission.PAYMENTS_READ)
        stmt = select(PaymentRecord).order_by(PaymentRecord.created_at.desc()).limit(min(limit, 500))
        if status:
            stmt = stmt.where(PaymentRecord.status == status)
        async with self.db.session() as s:
            rows = list(await s.scalars(stmt))
        codes = await self.codes_of(i for r in rows for i in _paid_for(r))
        return [
            {
                **payment_view(r),
                "orders": [{"id": i, "code": codes[i]} for i in _paid_for(r) if i in codes],
                # An order's share of a mixed cart's payment: the same money, not money that came as well.
                "part_of": r.reference.rsplit("-", 1)[0] if r.parent_id else None,
            }
            for r in rows
        ]

    async def payments_for_order(self, order_id: str) -> list[dict[str, Any]]:
        async with self.db.session() as s:
            rows = (
                await s.execute(
                    select(PaymentRecord)
                    .where(PaymentRecord.order_id == order_id)
                    .order_by(PaymentRecord.created_at)
                )
            ).scalars()
            return [payment_view(r) for r in rows]

    async def refund_on_record(self, order: Order, key: str, wanted_kobo: int) -> bool:
        """Whether all of the refund an order's status change asked for is on record: on a split bill it can have stopped
        after some of the payers. Less than was asked for is all there is when a customer's bank had taken the rest. An
        order can have others: one that was rejected, one made earlier, a payment made twice."""
        async with self.db.session() as s:
            recorded, left = await self._on_record(s, order, refund_key(order.id, key))
        return sum(recorded.values()) >= wanted_kobo or not left

    async def orders_paid_twice(self, since: datetime, before: datetime) -> list[str]:
        """Orders that were paid with more than one whole payment, the last one made in this time, and that still have some of
        that money (used by the sweep). One of them can have gone back long ago. Shares of a split bill are not counted:
        there, several payments are how the order is paid."""
        async with self.db.session() as s:
            rows = await s.execute(
                select(PaymentRecord.order_id)
                .where(
                    PaymentRecord.order_id.is_not(None),
                    PaymentRecord.purpose == "order",
                    PaymentRecord.status == "succeeded",
                )
                .group_by(PaymentRecord.order_id)
                .having(func.count() > 1)
                .having(func.sum(PaymentRecord.refunded_kobo) < func.sum(PaymentRecord.amount_kobo))
                .having(func.max(PaymentRecord.updated_at) >= since)
                .having(func.max(PaymentRecord.updated_at) < before)
                .limit(500)
            )
            return [str(oid) for oid in rows.scalars()]

    async def orders_paid_late(self, since: datetime) -> list[str]:
        """Orders that somebody wanted to pay before this time and whose money came in after it (used by the sweep). Nearly all
        of them were called off long before."""
        # Of a cart with several orders: each gets its own payment when the page is paid.
        page = aliased(PaymentRecord)
        async with self.db.session() as s:
            rows = await s.execute(
                select(PaymentRecord.order_id)
                .distinct()
                .outerjoin(page, page.id == PaymentRecord.parent_id)
                .where(
                    PaymentRecord.order_id.is_not(None),
                    PaymentRecord.status == "succeeded",
                    PaymentRecord.paid_at >= since,
                    func.coalesce(page.created_at, PaymentRecord.created_at) < since,
                )
                .limit(500)
            )
            return [str(oid) for oid in rows.scalars()]

    async def unrefunded_payments(self, order_ids: list[str]) -> list[dict[str, Any]]:
        """Money still held for these orders that nobody has asked back yet, whatever became of that (used by the sweep):
        all of a payment, or the rest of one."""
        if not order_ids:
            return []
        asked_back = (
            select(func.coalesce(func.sum(RefundRecord.amount_kobo), 0))
            .where(RefundRecord.payment_id == PaymentRecord.id)
            .scalar_subquery()
        )
        async with self.db.session() as s:
            rows = (
                await s.execute(
                    select(PaymentRecord)
                    .where(
                        PaymentRecord.order_id.in_(order_ids),
                        PaymentRecord.status == "succeeded",
                        PaymentRecord.refunded_kobo < PaymentRecord.amount_kobo,
                        asked_back < PaymentRecord.amount_kobo,
                    )
                    .order_by(PaymentRecord.created_at)
                )
            ).scalars()
            return [
                {
                    "id": r.id,
                    "order_id": r.order_id,
                    "reference": r.reference,
                    "amount_kobo": r.amount_kobo,
                    "refunded_kobo": r.refunded_kobo,
                    "updated_at": _aware(r.updated_at),
                }
                for r in rows
            ]

    # ============================================================================ settlement
    async def _bear_chargebacks(
        self, s: AsyncSession, order: Order, payments: Sequence[PaymentRecord]
    ) -> None:
        """What customers' banks took of an order's price before it was completed. Counted when it is settled, as the order can
        have become smaller since, and once. Safe to repeat."""
        shares, rows, taken = await self._shares(order), await self._refunds_of(s, payments), 0
        for p in payments:
            before = [
                r for r in rows[p.id] if r.reason_code != "chargeback" or r.stage == "before_completion"
            ]
            taken += _standing(p, order, shares, before).bank
        if taken := min(taken, order.breakdown.total_kobo):
            parts = spread(taken, paid_parts(order))
            await self.ledger.post(
                s,
                kind="chargeback",
                idempotency_key=f"order:{order.id}:borne",
                postings=postings.borne_by_us(order, parts),
                created_by="system",
                reference=order.short_code,
                order_id=order.id,
                description=f"Order {order.short_code}: a customer's bank took this back, and it arrived",
                metadata={"parts": parts},
            )

    async def settle_completed_order(self, order: Order) -> bool:
        if order.is_leg:
            return await self.settle_leg(order, order.settlement.rider_pay_kobo)
        async with self.db.transaction() as s:
            # Locked: a bank that takes the money back at this moment has to know whether the order is settled.
            captured = list(
                await s.scalars(
                    select(PaymentRecord)
                    .where(PaymentRecord.order_id == order.id, PaymentRecord.status == "succeeded")
                    .order_by(PaymentRecord.created_at)
                    .with_for_update()
                )
            )
            if not captured:  # never recognise revenue for money that was not received
                log_event(logger, "settlement skipped: no captured payment", logging.ERROR, order_id=order.id)
                return False
            # Nor for money that is going back: a refund started before the order completed (asked for, on its
            # way, made or failed and waiting to be tried again) is not the shop's or the rider's to earn. A
            # second payment refunded as a duplicate leaves the first one whole, so the order still settles. So does one
            # whose money the customer's bank took: that is ours to bear, and neither the shop's nor the rider's fault.
            going_back = await s.scalar(
                select(func.coalesce(func.sum(RefundRecord.amount_kobo), 0)).where(
                    RefundRecord.order_id == order.id,
                    RefundRecord.stage == "before_completion",
                    RefundRecord.status.not_in(ENDED_REFUNDS),
                    func.coalesce(RefundRecord.reason_code, "") != "chargeback",
                )
            )
            if sum(p.amount_kobo for p in captured) - int(going_back or 0) < order.breakdown.total_kobo:
                log_event(
                    logger,
                    "settlement skipped: the order was refunded before it completed",
                    logging.ERROR,
                    order_id=order.id,
                )
                return False
            _, created = await self.ledger.post(
                s,
                kind="order_settlement",
                idempotency_key=f"order:{order.id}:settlement",
                postings=postings.waybill_completed(order)
                if order.is_waybill
                else postings.order_completed(order),
                created_by="system",
                reference=order.short_code,
                order_id=order.id,
                description=f"Order {order.short_code} completed",
                metadata={"restaurant_id": order.restaurant_id, "rider_id": order.rider_id},
            )
            if created and not order.is_parcel and not order.is_waybill:  # courier jobs earn no commission
                s.add(
                    CommissionRecord(
                        order_id=order.id,
                        restaurant_id=order.restaurant_id,
                        base_kobo=order.breakdown.subtotal_kobo,
                        commission_bps=order.settlement.commission_bps,
                        commission_kobo=order.settlement.commission_kobo,
                    )
                )
            if paid := await self.ledger.compensated(s, order.id):
                await self.ledger.post(
                    s,
                    kind="compensation",
                    idempotency_key=f"order:{order.id}:compensation:returned",
                    postings=postings.compensation_returned(paid),
                    created_by="system",
                    reference=order.short_code,
                    order_id=order.id,
                    description=f"Order {order.short_code} did arrive: paid for as usual, not all the same",
                )
            await self._bear_chargebacks(s, order, captured)
        await self.repos.orders.update(order.id, {"settled_at": utcnow()})
        return created

    async def settle_leg(self, order: Order, pay_kobo: int) -> bool:
        """A waybill's first- or last-mile rider job is over: the rider is paid now, as a cost of the shipment.
        The customer's money is recognised when the whole waybill completes."""
        created = False
        if order.rider_id and pay_kobo > 0:
            async with self.db.transaction() as s:
                _, created = await self.ledger.post(
                    s,
                    kind="waybill_leg",
                    idempotency_key=f"order:{order.id}:settlement",
                    postings=postings.leg_rider_pay(order.rider_id, pay_kobo),
                    created_by="system",
                    reference=order.short_code,
                    order_id=order.leg_of,
                    description=f"Rider leg {order.short_code} of waybill",
                    metadata={"leg_order_id": order.id, "leg": order.leg_kind, "rider_id": order.rider_id},
                )
        await self.repos.orders.update(order.id, {"settled_at": utcnow()})
        return created


def share_key(order_id: str | None, uid: str, key: str) -> str:
    return f"share:{order_id}:{uid}:{key}"


def refund_key(order_id: str, event_id: str) -> str:
    """The refund that this step of the order asked for."""
    return f"order:{order_id}:refund:{event_id}"


def _asked_for_with(key: str) -> ColumnElement[bool]:
    """Every refund that was asked for with this key: on a split bill there is one per payer."""
    return or_(
        RefundRecord.idempotency_key == key,
        RefundRecord.idempotency_key.startswith(f"{key}:", autoescape=True),
    )


def _for_order(payment: PaymentRecord, order: Order, shares: Sequence[GroupShare]) -> int:
    """How much of a payment the order is paid with: all of it, or nothing when it came twice or too late. On a split bill,
    the shares that it settled: somebody can pay more than was open by then."""
    if payment.purpose == "group_share" and shares:
        return sum(share.amount_kobo for share in shares if share.payment_reference == payment.reference)
    pays = payment.purpose == "group_share" or order.payment.reference in (None, payment.reference)
    return payment.amount_kobo if pays else 0


def _pays(payment: PaymentRecord, order: Order, shares: Sequence[GroupShare]) -> int:
    """What a payment pays of the order as the order is now: something can have been sold out since it was paid."""
    pays = _for_order(payment, order, shares)
    if not pays:
        return 0
    settled = {share.uid for share in shares if share.payment_reference == payment.reference}
    sold_out = sum(c.refund_kobo for c in order.changes if not shares or c.member_uid in settled)
    return max(0, pays - sold_out)


def _standing(
    payment: PaymentRecord,
    order: Order | None,
    shares: Sequence[GroupShare],
    refunds: Sequence[RefundRecord],
    *,
    made: bool = False,
    but: RefundRecord | None = None,
) -> Standing:
    """How a payment stands with its order, by all of its `refunds`. What a bank takes counts first for what we owed the
    customer apart from the order, and only then for the order: they have it back, and the order goes on being paid.
    `made`: of our own refunds of the order, only those that are back with the customer. `but`: as if this one were not
    there."""
    # Money that came too late, or that was not what we asked for, never paid for the order that it names.
    other = any(r.reason_code in ("late_payment", "payment_mismatch") for r in refunds)
    price = 0 if order is None or other else _pays(payment, order, shares)
    back = [r for r in refunds if r is not but and r.status not in ENDED_REFUNDS]
    apart = sum(r.amount_kobo for r in back if r.reason_code in APART)
    bank = sum(r.amount_kobo for r in back if r.reason_code == "chargeback")
    ours = sum(
        r.amount_kobo
        for r in back
        if r.reason_code not in (*APART, "chargeback") and (not made or r.status == "succeeded")
    )
    owed = max(0, payment.amount_kobo - price - apart)
    return Standing(price=price, ours=ours, bank=min(price, max(0, bank - owed)), owed=max(0, owed - bank))


def _divided(kobo: int, payments: Sequence[PaymentRecord], away: Mapping[str, int]) -> dict[str, int]:
    """What a bank took of a charge, over the payments of its orders: first what they still have, then what is on its way back
    (`away`, by payment), and then what we had given back before. Of the last two something went back twice."""
    rest, takes = kobo, dict.fromkeys((p.id for p in payments), 0)
    for has in (
        {p.id: p.amount_kobo - p.refunded_kobo - away[p.id] for p in payments},
        away,
        {p.id: p.refunded_kobo for p in payments},
    ):
        for pid in takes:
            more = min(rest, max(0, has[pid]))
            takes[pid] += more
            rest -= more
    takes[payments[-1].id] += rest
    return takes


def by_dispute(refunds: Iterable[RefundRecord]) -> list[list[RefundRecord]]:
    """What customers' banks took back, each dispute by itself: of a mixed cart it is there once per order."""
    disputes: dict[str, list[RefundRecord]] = {}
    for r in refunds:
        if r.reason_code == "chargeback":
            disputes.setdefault(r.idempotency_key.rpartition(":")[0], []).append(r)
    return list(disputes.values())


def _sum_of(refunds: Iterable[RefundRecord]) -> int:
    return sum(r.amount_kobo for r in refunds)


def _again(rec: RefundRecord) -> Wanted:
    """What this refund was for. Who is paid all the same had their money when it was agreed to."""
    return Wanted(
        order_id=rec.order_id,
        reason=rec.reason,
        liability=rec.liability,  # type: ignore[arg-type]
        stage=rec.stage,  # type: ignore[arg-type]
        requested_by=rec.requested_by,
        requested_by_name=rec.requested_by_name,
        reason_code=rec.reason_code,
        lines=tuple(rec.lines or ()),
        ticket_id=rec.ticket_id,
    )


def _same_charge(payment: PaymentRecord) -> ColumnElement[bool]:
    """The payment itself; of a mixed cart, all the orders that were paid with that one charge."""
    if payment.parent_id:
        return PaymentRecord.parent_id == payment.parent_id
    return PaymentRecord.id == payment.id


def _about_an_earlier_attempt(rec: RefundRecord, number: str | None, asked: datetime | None) -> bool:
    """The refund was sent again, or to another account, while the provider answered. How it stood before that says nothing
    about the attempt that is on its way now, and must not take the place of its number."""
    if number is not None and number in (rec.former_numbers or ()):
        return rec.status != "failed"
    return asked is not None and rec.sent_at is not None and _aware(rec.sent_at) > asked


def _sent(rec: RefundRecord) -> datetime:
    return _aware(rec.sent_at or rec.decided_at or rec.created_at)


def _covered(covers: Sequence[Mapping[str, Any]] | None) -> list[str]:
    """The orders that a mixed cart was paid for."""
    return [str(cover["order_id"]) for cover in covers or ()]


def _paid_news(payment: PaymentRecord) -> tuple[str, dict[str, Any]]:
    """The event that a payment for an order, or for a share of a group's order, is on the books."""
    news = {
        "order_id": payment.order_id,
        "payment_id": payment.id,
        "provider": payment.provider,
        "reference": payment.reference,
        "amount_kobo": payment.amount_kobo,
        "paid_at": (payment.paid_at or utcnow()).isoformat(),
    }
    if payment.purpose == "group_share":
        # Of the host, "rest": what nobody had paid yet. (The key says for what the page was opened: `GroupOrderService.pay`.)
        rest = payment.idempotency_key.startswith(share_key(payment.order_id, payment.customer_id, "rest:"))
        return "group_share.paid", {**news, "customer_id": payment.customer_id, "rest": rest}
    return "payment.succeeded", {**news, "split_amount_kobo": payment.split_amount_kobo}


def _whole(value: Any) -> int | None:
    """An amount from an event, when it is a whole number of kobo."""
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    return int(amount) if amount.is_finite() and amount == amount.to_integral_value() else None


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
