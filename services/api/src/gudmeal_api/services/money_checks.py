"""The daily check (ADR-0041): does what the payment provider says about a day match our books? It compares both lists of
payments and refunds, puts right what the provider has settled without us hearing of it, books what the provider kept for
itself, and tells the team about everything else."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select

from ..domain.hours import LAGOS
from ..domain.money import format_naira
from ..errors import DomainError, ValidationFailed
from ..ledger import ledger as postings
from ..ledger.db import Database
from ..ledger.ledger import LedgerService
from ..ledger.tables import CheckRun, PaymentRecord, RefundRecord, new_id
from ..payments.base import PaymentProvider, ProviderCharge, ProviderRefund
from ..security.rbac import Permission, Principal, require
from .payments import PaymentService
from .watch import OrderWatch

logger = logging.getLogger(__name__)
DAILY = "daily"
#: A day whose check could not be finished is checked again on the days after it.
CATCH_UP = 3
#: The provider's clock and ours say midnight a little apart.
MARGIN = timedelta(hours=1)
MOST_DETAILS = 200


def utcnow() -> datetime:
    return datetime.now(UTC)


def _bounds(day: date) -> tuple[datetime, datetime]:
    """A day in Nigerian time."""
    start = datetime.combine(day, time(), LAGOS)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


@dataclass
class _Found:
    checked: int = 0
    changed: int = 0
    errors: int = 0
    differences: list[dict[str, Any]] = field(default_factory=list)

    def differs(self, what: str, text: str, **facts: Any) -> None:
        self.differences.append({"what": what, "text": text, **facts})


class MoneyChecks:
    def __init__(
        self, db: Database, ledger: LedgerService, payments: PaymentService, watch: OrderWatch
    ) -> None:
        self.db = db
        self.ledger = ledger
        self.payments = payments
        self.watch = watch

    # ============================================================================ running
    async def daily(self) -> dict[str, int]:
        """The job of every night: yesterday, and the days before whose check could not be finished."""
        yesterday = utcnow().astimezone(LAGOS).date() - timedelta(days=1)
        totals = {"days": 0, "checked": 0, "changed": 0, "errors": 0, "differences": 0}
        for back in reversed(range(CATCH_UP)):
            day = yesterday - timedelta(days=back)
            if back and not await self._unfinished(day):
                continue
            run = await self.run(day)
            totals["days"] += 1
            for key in ("checked", "changed", "errors", "differences"):
                totals[key] += int(run[key])
        return totals

    async def again(self, principal: Principal, day: date) -> dict[str, Any]:
        """Finance has put something right and wants to know whether the day is in order now."""
        require(principal, Permission.REFUNDS_APPROVE)
        today = utcnow().astimezone(LAGOS).date()
        if not today - timedelta(days=60) <= day < today:
            raise ValidationFailed(
                "Choose a day of the last two months, up to yesterday", details={"field": "day"}
            )
        return await self.run(day)

    async def recent(self, principal: Principal, limit: int = 30) -> list[dict[str, Any]]:
        require(principal, Permission.LEDGER_READ)
        async with self.db.session() as s:
            runs = await s.scalars(
                select(CheckRun).order_by(CheckRun.started_at.desc()).limit(min(max(limit, 1), 100))
            )
            return [_view(r) for r in runs]

    async def _unfinished(self, day: date) -> bool:
        """There was a check of this day, and it could not see everything."""
        since, _ = _bounds(day)
        async with self.db.session() as s:
            errors = await s.scalar(
                select(CheckRun.errors)
                .where(CheckRun.kind == DAILY, CheckRun.period_start == since)
                .order_by(CheckRun.started_at.desc())
                .limit(1)
            )
        return bool(errors)

    async def run(self, day: date) -> dict[str, Any]:
        started = utcnow()
        since, until = _bounds(day)
        found = _Found()
        for name, provider in self.payments.providers.items():
            if not provider.supports_lists:
                continue
            try:
                await self._payments(name, provider, since, until, found)
                await self._refunds(name, provider, since, until, found)
            except DomainError as exc:
                found.errors += 1
                found.differs("not_compared", f"{name.capitalize()} could not be compared: {exc.message}")
                logger.warning("daily money check stopped", extra={"extra_fields": {"provider": name}})
        await self._books(found)
        async with self.db.transaction() as s:
            run = CheckRun(
                id=new_id(),
                kind=DAILY,
                period_start=since,
                period_end=until,
                started_at=started,
                finished_at=utcnow(),
                checked=found.checked,
                changed=found.changed,
                errors=found.errors,
                differences=len(found.differences),
                details={"differences": found.differences[:MOST_DETAILS]},
            )
            s.add(run)
            await s.flush()
            view = _view(run)
        if found.differences:
            first = " ".join(d["text"] for d in found.differences[:3])
            more = len(found.differences) - 3
            await self.watch.books_differ(
                day.isoformat(), f"{first}{f' And {more} more: see the Checks page.' if more > 0 else ''}"
            )
        return view

    # ============================================================================ comparing
    async def _payments(
        self, name: str, provider: PaymentProvider, since: datetime, until: datetime, found: _Found
    ) -> None:
        listed = {c.reference: c for c in await provider.charges_between(since - MARGIN, until + MARGIN)}
        that_day = [c for c in listed.values() if since <= c.paid_at < until]
        ours = await self._by_reference(name, [c.reference for c in that_day])
        for charge in that_day:
            found.checked += 1
            rec = ours.get(charge.reference)
            if rec is not None and rec.status not in ("succeeded", "flagged"):  # its message never reached us
                await self.payments.verify_reference(rec.reference, source="reconcile")
                rec = (await self._by_reference(name, [charge.reference])).get(charge.reference)
                found.changed += 1
            await self._charge(name, charge, rec, found)
        async with self.db.session() as s:
            here = (
                await s.scalars(
                    select(PaymentRecord).where(
                        PaymentRecord.provider == name,
                        PaymentRecord.status == "succeeded",
                        PaymentRecord.parent_id.is_(None),  # a share of a cart is one charge with the others
                        PaymentRecord.paid_at >= since,
                        PaymentRecord.paid_at < until,
                    )
                )
            ).all()
        for rec in here:
            if rec.reference not in listed:
                found.checked += 1
                found.differs(
                    "missing_at_provider",
                    f"Our books say that {format_naira(rec.amount_kobo)} was paid ({rec.reference}), but it is not on "
                    f"{name.capitalize()}'s list.",
                    reference=rec.reference,
                    order_id=rec.order_id,
                    amount_kobo=rec.amount_kobo,
                )

    async def _charge(
        self, name: str, charge: ProviderCharge, rec: PaymentRecord | None, found: _Found
    ) -> None:
        facts = {"reference": charge.reference, "amount_kobo": charge.amount_kobo}
        if rec is None:
            found.differs(
                "unknown_payment",
                f"{name.capitalize()} received {format_naira(charge.amount_kobo)} ({charge.reference}), and we don't know "
                "what for.",
                **facts,
            )
            return
        if rec.status == "flagged":
            return  # there is an alert about it already, until finance has decided
        if rec.status != "succeeded" or rec.amount_kobo != charge.amount_kobo:
            found.differs(
                "payment_differs",
                f"{name.capitalize()} received {format_naira(charge.amount_kobo)} ({charge.reference}); our books say "
                f"{format_naira(rec.amount_kobo)}, {rec.status}.",
                order_id=rec.order_id,
                **facts,
            )
            return
        if charge.fee_kobo > 0:
            async with self.db.transaction() as s:
                await self.ledger.post(
                    s,
                    kind="provider_fee",
                    idempotency_key=f"fees:{rec.id}",
                    postings=postings.provider_fee(name, charge.fee_kobo),
                    created_by="daily-check",
                    reference=rec.reference,
                    order_id=rec.order_id,
                    description=f"{name.capitalize()}'s fee for {rec.reference}",
                )

    async def _refunds(
        self, name: str, provider: PaymentProvider, since: datetime, until: datetime, found: _Found
    ) -> None:
        for made in await provider.refunds_between(since, until):
            found.checked += 1
            rec = await self._refund(name, made)
            facts = {
                "reference": made.reference,
                "provider_refund_id": made.provider_refund_id,
                "amount_kobo": made.amount_kobo,
            }
            if rec is None:
                if made.status != "failed":
                    found.differs(
                        "unknown_refund",
                        f"{name.capitalize()} refunded {format_naira(made.amount_kobo)} of {made.reference}, and we "
                        "know nothing about it.",
                        **facts,
                    )
                continue
            if made.status in ("processed", "failed", "needs_attention") and rec.status == "processing":
                await self.payments.look_at_refund(rec.id)  # its message never reached us
                found.changed += 1
            elif made.status == "failed" and rec.status == "succeeded":
                found.differs(
                    "refund_differs",
                    f"Our books say that {format_naira(made.amount_kobo)} of {made.reference} was refunded, but "
                    f"{name.capitalize()} says that it failed.",
                    order_id=rec.order_id,
                    **facts,
                )

    async def _refund(self, name: str, made: ProviderRefund) -> RefundRecord | None:
        async with self.db.session() as s:
            rec = await s.scalar(
                select(RefundRecord).where(RefundRecord.provider_refund_id == made.provider_refund_id)
            )
            if rec is not None:
                return rec
            payment = await s.scalar(
                select(PaymentRecord).where(
                    PaymentRecord.reference == made.reference, PaymentRecord.provider == name
                )
            )
            if payment is None:
                return None
            shares = select(PaymentRecord.id).where(PaymentRecord.parent_id == payment.id)
            same = RefundRecord.payment_id.in_([payment.id]) | RefundRecord.payment_id.in_(shares)
            stmt = select(RefundRecord).where(same, RefundRecord.provider_refund_id.is_(None))
            if made.dispute:  # the bank took it back: it can be spread over several orders of a cart
                return await s.scalar(stmt.where(RefundRecord.reason_code == "chargeback").limit(1))
            return await s.scalar(
                stmt.where(RefundRecord.amount_kobo == made.amount_kobo)
                .order_by(RefundRecord.created_at.desc())
                .limit(1)
            )

    async def _books(self, found: _Found) -> None:
        async with self.db.session() as s:
            balance = await self.ledger.trial_balance(s)
        if balance["debits_kobo"] != balance["credits_kobo"]:
            found.differs(
                "books_do_not_balance",
                "Our books do not balance: what was booked on one side is not what was booked on the other.",
                **balance,
            )

    async def _by_reference(self, name: str, references: Sequence[str]) -> dict[str, PaymentRecord]:
        rows: dict[str, PaymentRecord] = {}
        async with self.db.session() as s:
            for some in _chunks(references, 500):
                for rec in await s.scalars(
                    select(PaymentRecord).where(
                        PaymentRecord.provider == name, PaymentRecord.reference.in_(some)
                    )
                ):
                    rows[rec.reference] = rec
        return rows


def _chunks(items: Sequence[str], size: int) -> Iterable[Sequence[str]]:
    for at in range(0, len(items), size):
        yield items[at : at + size]


def _view(run: CheckRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "kind": run.kind,
        "day": run.period_start.astimezone(LAGOS).date().isoformat(),
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "checked": run.checked,
        "changed": run.changed,
        "errors": run.errors,
        "differences": run.differences,
        "details": run.details.get("differences", []),
    }
