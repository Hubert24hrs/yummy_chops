"""The daily check (ADR-0041): does what the payment provider says about a day match our books? It compares both lists of
payments and refunds, both ways, puts right what the provider has settled without us hearing of it, books what the provider
kept for itself, and tells the team about everything else."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal

from sqlalchemy import func, or_, select

from ..domain.hours import LAGOS
from ..domain.money import format_naira
from ..domain.wording import on_day
from ..errors import DomainError, PaymentProviderError, ValidationFailed
from ..ledger import ledger as postings
from ..ledger.db import Database
from ..ledger.ledger import LedgerService
from ..ledger.tables import CheckRun, PaymentEvent, PaymentRecord, RefundRecord, new_id
from ..payments.base import PaymentProvider, ProviderCharge, ProviderRefund, has_none, name_of
from ..security.rbac import Permission, Principal, require
from .payments import PaymentService, by_dispute
from .watch import OrderWatch

logger = logging.getLogger(__name__)
DAILY = "daily"
#: A day whose check could not be finished, or never ran, is checked on the nights after it: this many days in all.
CATCH_UP = 7
#: The job of the night is started from outside: when it has not come for this long, somebody has to know.
MISSED_AFTER = timedelta(hours=36)
#: The provider's clock and ours say midnight a little apart.
MARGIN = timedelta(hours=1)
#: So many payments on one day, and the provider has told us of none of them: its messages go somewhere else.
TOLD_OF_NONE = 3
MOST_DETAILS = 200
#: Titles of the alert when nothing is known to be wrong: the provider did not answer, or has no lists that we can read.
NOT_YET = "The books could not be compared yet"
BY_HAND = "Some payments have to be compared by hand"
#: Our refunds that the provider was never asked to make, and what is the matter with them.
NOT_SENT = {
    "requested": "still waits for a decision",
    "approved": "has not been sent yet",
    "rejected": "was not agreed to",
    "called_off": "was called off",
}
#: What the provider can say about one that did not end well yet, and we know it.
NO_NEWS = {
    "processing": ("pending",),
    "needs_attention": ("pending", "needs_attention"),
    "failed": ("failed",),
}
#: The attempt at a refund that a number belongs to; or the number is that of another payment's refund.
_Attempt = Literal["last", "earlier", "other_payment"]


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
        """The job of every night: yesterday, and the days before whose check could not be finished or never ran."""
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
        await self._is_told(yesterday)
        return totals

    async def _is_told(self, day: date) -> None:
        """Does the provider still tell us by itself? How a payment went we ask as well, so nobody would notice. But that a
        customer's bank wants money back, only the provider tells, and it has to be answered in time."""
        since, until = _bounds(day)
        for name in self._listed():
            here = PaymentRecord.provider == name, PaymentRecord.parent_id.is_(None)
            paid = select(func.count(PaymentRecord.id)).where(
                *here, PaymentRecord.paid_at >= since, PaymentRecord.paid_at < until
            )
            told = select(PaymentEvent.id).where(
                PaymentEvent.provider == name,
                PaymentEvent.source == "webhook",
                PaymentEvent.received_at >= since,
            )
            async with self.db.session() as s:
                many, heard = await s.scalar(paid) or 0, await s.scalar(select(told.exists()))
            if heard:
                await self.watch.books_agree(f"messages-{name}", "its messages reach us again")
            elif many >= TOLD_OF_NONE:
                there = name_of(name)
                await self.watch.books_differ(
                    f"messages-{name}",
                    f"{there} took {many} payments {on_day(since)} and told us of none of them. Orders go on all the same, "
                    "because we ask as well. But we would not hear that a customer's bank wants money back. Check the "
                    f"webhook address in the settings of {there}.",
                    title="The payment provider's messages do not reach us",
                )

    async def look_for_missed(self) -> int:
        """Of the sweep: is the job of the night still there? Without it nobody would notice that nothing is compared."""
        now = utcnow()
        names = [name for name in self._listed() if name != "local_sandbox"]  # a test server's stand-in
        async with self.db.session() as s:
            last = await s.scalar(select(func.max(CheckRun.started_at)).where(CheckRun.kind == DAILY))
            waiting = last is None or last < now - MISSED_AFTER
            if waiting:
                paid = select(PaymentRecord.id).where(
                    PaymentRecord.provider.in_(names), PaymentRecord.paid_at < now - MISSED_AFTER
                )
                waiting = bool(await s.scalar(select(paid.exists())))
        if not waiting:
            await self.watch.books_agree("missed")
            return 0
        since = f"The last check was {on_day(last)}" if last else "No check has run yet"
        return await self.watch.books_differ(
            "missed",
            f"{since}, and it should run every night. Press Check again on the Checks page for the days since then, and see "
            "that the nightly job (daily-check) is there and does not fail.",
            title="Nobody compares our books with the payment provider",
        )

    def _listed(self) -> list[str]:
        """The providers whose lists we can read."""
        return [name for name, provider in self.payments.providers.items() if provider.supports_lists]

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
            views = [_view(r) for r in runs]
        return await self._with_codes(views)

    async def _unfinished(self, day: date) -> bool:
        """The check of this day could not see everything; or there was none, although there is something to compare."""
        since, until = _bounds(day)
        names = self._listed()
        paid = select(PaymentRecord.id).where(
            PaymentRecord.provider.in_(names), PaymentRecord.paid_at >= since, PaymentRecord.paid_at < until
        )
        refunded = (
            select(RefundRecord.id)
            .join(PaymentRecord, PaymentRecord.id == RefundRecord.payment_id)
            .where(
                PaymentRecord.provider.in_(names),
                RefundRecord.sent_at >= since,
                RefundRecord.sent_at < until,
            )
        )
        async with self.db.session() as s:
            errors = await s.scalar(
                select(CheckRun.errors)
                .where(CheckRun.kind == DAILY, CheckRun.period_start == since)
                .order_by(CheckRun.started_at.desc())
                .limit(1)
            )
            if errors is None:
                return bool(await s.scalar(select(or_(paid.exists(), refunded.exists()))))
        return bool(errors)

    async def run(self, day: date) -> dict[str, Any]:
        started = utcnow()
        since, until = _bounds(day)
        found = _Found()
        for name, provider in self.payments.providers.items():
            if not provider.supports_lists:
                await self._not_compared(name, since, until, found)
                continue
            try:
                await self._payments(name, provider, since, until, found)
                await self._refunds(name, provider, since, until, found)
            except DomainError as exc:
                found.errors += 1
                found.differs("not_compared", f"{name_of(name)} could not be compared: {exc.message}")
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
            text = " ".join(d["text"] for d in found.differences[:3])
            more = len(found.differences) - 3
            if more > 0:
                text += f" And {more} more: see the Checks page."
            if found.errors:
                text += (
                    " The next nightly check tries this day again, or press Check again on the Checks page."
                )
            unclear = all(d["what"] == "not_compared" for d in found.differences)  # they may well match
            title = {"title": NOT_YET if found.errors else BY_HAND} if unclear else {}
            await self.watch.books_differ(day.isoformat(), text, **title)
        else:
            await self.watch.books_agree(day.isoformat())
        return (await self._with_codes([view]))[0]

    async def _with_codes(self, views: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Every order that the team reads about, with the code that everybody knows it by."""
        about = [d for view in views for d in view["details"] if d.get("order_id")]
        codes = await self.payments.codes_of(d["order_id"] for d in about)
        for d in about:
            d["order_code"] = codes.get(d["order_id"])
        return views

    # ============================================================================ comparing
    async def _not_compared(self, name: str, since: datetime, until: datetime, found: _Found) -> None:
        """A provider whose lists we can't read: what came through it that day has to be looked up there."""
        that_day = (
            PaymentRecord.provider == name,
            PaymentRecord.parent_id.is_(None),
            PaymentRecord.paid_at >= since,
            PaymentRecord.paid_at < until,
        )
        async with self.db.session() as s:
            many, kobo = (
                await s.execute(
                    select(func.count(PaymentRecord.id), func.sum(PaymentRecord.amount_kobo)).where(*that_day)
                )
            ).one()
        if many:
            there = name_of(name)
            found.differs(
                "not_compared",
                f"Payments through {there}: {many}, together {format_naira(int(kobo))}. They are not compared, because we "
                f"can't read its lists. Look them up on {there}'s own pages; the fees it takes are not on our books either.",
            )

    async def _payments(
        self, name: str, provider: PaymentProvider, since: datetime, until: datetime, found: _Found
    ) -> None:
        listed = {c.reference: c for c in await provider.charges_between(since - MARGIN, until + MARGIN)}
        that_day = [c for c in listed.values() if since <= c.paid_at < until]
        ours = await self._by_reference(name, [c.reference for c in that_day])
        for charge in that_day:
            found.checked += 1
            rec = ours.get(charge.reference)
            if charge.went_back and (rec is None or rec.status not in ("succeeded", "flagged")):
                continue  # it came and went, and was never on our books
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
            if rec.reference not in listed and not await self._knows(provider, rec):
                found.checked += 1
                found.differs(
                    "missing_at_provider",
                    f"Our books say that {format_naira(rec.amount_kobo)} was paid ({rec.reference}), but it is not on "
                    f"{name_of(name)}'s list.",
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
                f"{name_of(name)} received {format_naira(charge.amount_kobo)} ({charge.reference}), and we don't know "
                "what for.",
                **facts,
            )
            return
        # A flagged one has an alert already, until finance has decided; its fee was taken all the same.
        if rec.status != "flagged" and (rec.status != "succeeded" or rec.amount_kobo != charge.amount_kobo):
            found.differs(
                "payment_differs",
                f"{name_of(name)} received {format_naira(charge.amount_kobo)} ({charge.reference}); our books say "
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
                    description=f"{name_of(name)}'s fee for {rec.reference}",
                )

    async def _refunds(
        self, name: str, provider: PaymentProvider, since: datetime, until: datetime, found: _Found
    ) -> None:
        listed: set[str] = set()  # those of ours that are on it
        for made in await provider.refunds_between(since - MARGIN, until + MARGIN):
            rec, attempt = await self._refund(name, made, listed)
            if rec is not None:
                listed.add(rec.id)
            if since <= made.created_at < until:  # else it is looked at with the day before, or after
                found.checked += 1
                await self._made(name, made, rec, attempt, found)
        for rec, reference in await self._ours(name, since, until):
            if rec.id in listed or await self._has(provider, rec):
                continue
            found.checked += 1
            found.differs(
                "refund_missing_at_provider",
                f"Our books say that {format_naira(rec.amount_kobo)} of {reference} was refunded, but {name_of(name)} "
                "has no such refund.",
                reference=reference,
                provider_refund_id=rec.provider_refund_id,
                order_id=rec.order_id,
                amount_kobo=rec.amount_kobo,
            )

    async def _made(
        self, name: str, made: ProviderRefund, rec: RefundRecord | None, attempt: _Attempt, found: _Found
    ) -> None:
        """What the provider made, next to what our books say about it."""
        money, there = format_naira(made.amount_kobo), name_of(name)
        which = made.reference or "a payment that it does not name"
        facts = {
            "reference": made.reference,
            "provider_refund_id": made.provider_refund_id,
            "amount_kobo": made.amount_kobo,
            "order_id": rec.order_id if rec else None,
        }
        if rec is None:
            if made.status != "failed":
                found.differs(
                    "unknown_refund",
                    f"{there} refunded {money} of {which}, and we know nothing about it.",
                    **facts,
                )
            return
        if attempt == "earlier" and made.status == "failed":
            return  # that is why it was tried again
        if attempt == "other_payment":
            found.differs(
                "refund_of_another_payment",
                f"A refund on our books has the number {made.provider_refund_id}, and at {there} that is a refund of "
                f"another payment ({which}). Find out whether ours was made.",
                **facts,
            )
        elif made.amount_kobo != rec.amount_kobo and not (made.dispute or rec.reason_code == "chargeback"):
            found.differs(
                "refund_differs",
                f"{there} says that refund {made.provider_refund_id} of {which} is {money}, and our books say "
                f"{format_naira(rec.amount_kobo)}.",
                **facts,
            )
        elif attempt == "earlier" and rec.status != "failed":
            found.differs(
                "refunded_twice",
                f"{there} made a refund of {money} of {which} after all, and meanwhile it "
                f"{NOT_SENT.get(rec.status, 'was sent again')}: look whether too much went back.",
                **facts,
            )
        elif rec.status in NOT_SENT and made.provider_refund_id == rec.provider_refund_id:
            # It was with the provider, and stopped there; then the customer's bank took the money.
            if made.status not in ("failed", "needs_attention"):
                found.differs(
                    "refunded_twice",
                    f"{there} made a refund of {money} of {which} after all, and meanwhile it {NOT_SENT[rec.status]}: look "
                    "whether too much went back.",
                    **facts,
                )
        elif rec.status in NOT_SENT:
            if made.status != "failed":
                found.differs(
                    "refund_by_hand",
                    f"{there} refunded {money} of {which}, and our own refund of that amount {NOT_SENT[rec.status]}: "
                    f"somebody made it on {there}'s own pages.",
                    **facts,
                )
        elif rec.status == "succeeded":
            if made.status == "failed":
                found.differs(
                    "refund_differs",
                    f"Our books say that {money} of {which} was refunded, but {there} says that it failed.",
                    **facts,
                )
        elif made.status not in NO_NEWS[rec.status]:
            await self._look(there, which, made, rec, facts, found)

    async def _look(
        self,
        there: str,
        which: str,
        made: ProviderRefund,
        rec: RefundRecord,
        facts: dict[str, Any],
        found: _Found,
    ) -> None:
        """A refund went on at the provider, and its message never reached us."""
        why = ""
        try:
            if await self.payments.look_at_refund(rec.id):
                found.changed += 1
                return
        except ValidationFailed as exc:
            why = f" {exc.message}."  # its number is of something else. The rest of the day is compared all the same
        found.differs(
            "refund_differs",
            f"{there} says that the refund of {format_naira(made.amount_kobo)} of {which} is "
            f"{made.status.replace('_', ' ')}, and our books say {rec.status.replace('_', ' ')}.{why}",
            **facts,
        )

    async def _refund(
        self, name: str, made: ProviderRefund, listed: set[str]
    ) -> tuple[RefundRecord | None, _Attempt]:
        """Our refund that this is, and which attempt at it. `listed`: those that were found on the list already; one of ours
        is not two of theirs."""
        async with self.db.session() as s:
            rows = (
                await s.execute(
                    select(RefundRecord, PaymentRecord)
                    .join(PaymentRecord, PaymentRecord.id == RefundRecord.payment_id)
                    .where(
                        PaymentRecord.provider == name,
                        RefundRecord.provider_refund_id == made.provider_refund_id,
                    )
                    .limit(1)
                )
            ).all()
            for rec, payment in rows:
                cart = await s.get(PaymentRecord, payment.parent_id) if payment.parent_id else None
                same = made.reference in ("", payment.reference, cart.reference if cart else None)
                return rec, "last" if same else "other_payment"
            payment = await s.scalar(
                select(PaymentRecord).where(
                    PaymentRecord.reference == made.reference, PaymentRecord.provider == name
                )
            )
            if payment is None:
                return None, "last"
            shares = select(PaymentRecord.id).where(PaymentRecord.parent_id == payment.id)
            ours = list(
                await s.scalars(
                    select(RefundRecord)
                    .where(
                        or_(RefundRecord.payment_id == payment.id, RefundRecord.payment_id.in_(shares)),
                        RefundRecord.provider_refund_id.is_(None) | RefundRecord.former_numbers.is_not(None),
                    )
                    .order_by(RefundRecord.created_at.desc())
                )
            )
        for rec in ours:
            if made.provider_refund_id in (rec.former_numbers or ()):
                return rec, "earlier"
        unnamed = [r for r in ours if r.provider_refund_id is None]
        if made.dispute:  # the bank took it back: it can be spread over several orders of a cart
            return next((r for r in unnamed if r.reason_code == "chargeback"), None), "last"
        same_amount = [
            r
            for r in unnamed
            if r.amount_kobo == made.amount_kobo and r.reason_code != "chargeback" and r.id not in listed
        ]
        if made.status != "failed" and all(r.status in NOT_SENT for r in same_amount):
            for taken in by_dispute(unnamed):  # the list does not always say that it was a bank
                new = listed.isdisjoint(r.id for r in taken)
                if new and made.amount_kobo == sum(r.amount_kobo for r in taken):
                    return taken[0], "last"
        # Of several, the one that went out; one that nobody has sent only when there is no other.
        return min(same_amount, key=lambda r: r.status in NOT_SENT, default=None), "last"

    async def _ours(self, name: str, since: datetime, until: datetime) -> list[tuple[RefundRecord, str]]:
        """The refunds of a day that were made, as our books say. What a bank took back is not on a list of refunds."""
        async with self.db.session() as s:
            rows = await s.execute(
                select(RefundRecord, PaymentRecord.reference)
                .join(PaymentRecord, PaymentRecord.id == RefundRecord.payment_id)
                .where(
                    PaymentRecord.provider == name,
                    RefundRecord.status == "succeeded",
                    func.coalesce(RefundRecord.reason_code, "") != "chargeback",
                    RefundRecord.sent_at >= since,
                    RefundRecord.sent_at < until,
                )
            )
            return [(rec, reference) for rec, reference in rows]

    @staticmethod
    async def _knows(provider: PaymentProvider, rec: PaymentRecord) -> bool:
        """Whether the provider knows this payment by its reference, although it is not on the list of the day."""
        try:
            said = await provider.verify(rec.reference)
        except PaymentProviderError as exc:
            if has_none(exc):
                return False
            raise
        return said.status in ("success", "reversed") and said.amount_kobo == rec.amount_kobo

    @staticmethod
    async def _has(provider: PaymentProvider, rec: RefundRecord) -> bool:
        """Whether the provider knows it by its number: it can be on the list of another day, when it was tried again."""
        if rec.provider_refund_id is None:
            return False
        try:
            return (await provider.refund_status(rec.provider_refund_id)).status != "failed"
        except PaymentProviderError as exc:
            if has_none(exc):
                return False
            raise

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
        "details": [dict(d) for d in run.details.get("differences", [])],
    }
