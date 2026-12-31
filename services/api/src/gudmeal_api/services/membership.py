"""Yummy Chops Plus (ADR-0016): paying for a period, the reminder before it ends, member savings.

Benefits are applied by the pricing engine when a member's quote is priced (`QuoteService`); this service only
manages who is a member and until when. A membership period is created per verified payment (idempotent), so a
replayed webhook or event never extends a membership twice. Nothing is charged by itself: a membership ends unless the
member pays for another period (ADR-0038).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from ..domain.growth import Membership, PlusConfig, membership_active
from ..domain.models import MERCHANT_VERTICALS, OrderStatus
from ..domain.money import format_naira
from ..domain.notices import Notice
from ..domain.pricing import vat_inclusive_split
from ..errors import ValidationFailed
from ..ledger.db import Database
from ..ledger.ledger import LedgerService
from ..repositories import Repositories, Transaction, to_doc
from ..security.rbac import Permission, Principal, require
from .notices import Notifier
from .payments import PaymentService

logger = logging.getLogger(__name__)
RENEW_EARLY = timedelta(days=7)  # members can pay for the next period in the last week of the current one


def utcnow() -> datetime:
    return datetime.now(UTC)


def lagos_day(dt: datetime) -> str:
    return (dt + timedelta(hours=1)).strftime("%a %d %b %Y")


SERVICE_WORDS = {
    "food": "Food",
    "beauty": "Beauty",
    "grocery": "Groceries",
    "pharmacy": "Pharmacy",
    "market": "Foodstuff",
}


def services_text(verticals: list[str]) -> str:
    """How a benefit names the services it covers: "Food and Beauty"; every shop service reads
    "restaurant and shop"."""
    if {v.value for v in MERCHANT_VERTICALS} <= set(verticals):
        return "restaurant and shop"
    names = [SERVICE_WORDS.get(v, v.capitalize()) for v in verticals]
    if not names:
        return "eligible"
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def benefits_text(plan: PlusConfig, *, points: bool = True) -> list[str]:
    """`points`: whether orders bring points at the moment."""
    services = services_text(plan.verticals)
    out = []
    if plan.free_delivery_min_subtotal_kobo:
        out.append(
            f"Free delivery on {services} orders of {format_naira(plan.free_delivery_min_subtotal_kobo)} or more"
        )
    else:
        out.append(f"Free delivery on {services} orders")
    if plan.service_fee_discount_bps:
        pct = plan.service_fee_discount_bps / 100
        out.append(f"{pct:g}% off the service fee on {services} orders")
    if points and plan.points_multiplier > 1:
        out.append(f"{plan.points_multiplier}× Yummy points on every completed order")
    return out


class MembershipService:
    def __init__(
        self,
        repos: Repositories,
        payments: PaymentService,
        *,
        db: Database,
        ledger: LedgerService,
        notifier: Notifier,
    ) -> None:
        self.repos = repos
        self.payments = payments
        self.db = db
        self.ledger = ledger
        self.notifier = notifier

    # ------------------------------------------------------------------------------------------- reads
    async def get(self, uid: str) -> Membership | None:
        return await self.repos.memberships.get(uid)

    async def is_member(self, uid: str, now: datetime | None = None) -> bool:
        return membership_active(await self.get(uid), now or utcnow())

    async def plan_view(self) -> dict[str, Any]:
        cfg = await self.repos.get_pricing_config()
        plan = cfg.plus
        _, vat = vat_inclusive_split(plan.price_kobo, cfg.vat_bps)
        return {
            "enabled": plan.enabled,
            "price_kobo": plan.price_kobo,
            "vat_kobo": vat,
            "period_days": plan.period_days,
            "free_delivery_min_subtotal_kobo": plan.free_delivery_min_subtotal_kobo,
            "service_fee_discount_bps": plan.service_fee_discount_bps,
            "points_multiplier": plan.points_multiplier,
            "verticals": plan.verticals,
            "benefits": benefits_text(plan, points=(await self.repos.get_growth_config()).points_enabled),
        }

    async def overview(self, principal: Principal) -> dict[str, Any]:
        now = utcnow()
        m = await self.get(principal.uid)
        active = membership_active(m, now)
        membership = None
        if m is not None and m.periods > 0:
            membership = {
                "status": "active" if active else "expired",
                "member_since": m.member_since,
                "paid_through": m.paid_through,
                "paid_through_text": lagos_day(m.paid_through),
                "days_left": max(0, (m.paid_through - now).days) if active else 0,
                "can_renew": not active or m.paid_through <= now + RENEW_EARLY,
                "auto_renew": False,  # nothing renews by itself; apps from before ADR-0038 say it does without this
                "periods": m.periods,
                "savings_kobo": await self._savings(principal.uid, m.member_since),
            }
        return {"plan": await self.plan_view(), "member": active, "membership": membership}

    async def _savings(self, uid: str, since: datetime) -> int:
        orders = await self.repos.orders.find(where=[("customer_id", "==", uid)], limit=500)
        done = {OrderStatus.COMPLETED, OrderStatus.PARTIALLY_REFUNDED}
        return sum(
            o.breakdown.plus_savings_kobo for o in orders if o.status in done and o.created_at >= since
        )

    # ------------------------------------------------------------------------------------------- joining
    async def subscribe(
        self, principal: Principal, provider: str | None, idempotency_key: str
    ) -> dict[str, Any]:
        """Pay for a membership period. It starts when the payment is verified."""
        plan = (await self.repos.get_pricing_config()).plus
        if not plan.enabled:
            raise ValidationFailed("Yummy Chops Plus is not available right now")
        await self.start_paid(principal.uid)
        now = utcnow()
        m = await self.get(principal.uid)
        if m is not None and m.paid_through > now + RENEW_EARLY:
            raise ValidationFailed(
                f"You're already a Yummy Chops Plus member until {lagos_day(m.paid_through)}"
            )
        payment = await self.payments.start_plus_checkout(
            principal, plan.price_kobo, provider, idempotency_key
        )
        return {"payment": payment, **(await self.overview(principal))}

    async def start_paid(self, uid: str) -> None:
        """Counts what they have just paid, also when the news of it (`on_paid`) is still on its way. Whoever comes back
        from the payment page reads their membership at once, and would pay again. Every payment counts once."""
        paid = await self.payments.last_plus_payment(uid, utcnow() - timedelta(days=1))
        if paid is not None:
            await self.activate(
                uid=uid, payment_id=paid.id, reference=paid.reference, amount_kobo=paid.amount_kobo
            )

    async def on_paid(self, payload: dict[str, Any]) -> None:
        await self.activate(
            uid=str(payload["customer_id"]),
            payment_id=str(payload["payment_id"]),
            reference=str(payload.get("reference") or ""),
            amount_kobo=int(payload["amount_kobo"]),
        )

    async def activate(
        self, *, uid: str, payment_id: str, reference: str, amount_kobo: int
    ) -> Membership | None:
        """Add one period per verified payment, from now or from the end of the current period."""
        cfg = await self.repos.get_pricing_config()
        days = cfg.plus.period_days
        now = utcnow()

        async def fn(tx: Transaction) -> Membership | None:
            period_path = f"{self.repos.memberships.path(uid)}/periods/{payment_id}"
            if await tx.get(period_path) is not None:
                return None  # this payment already added its period
            doc = await tx.get(self.repos.memberships.path(uid))
            m = Membership.model_validate(doc) if doc else None
            start = m.paid_through if m is not None and m.paid_through > now else now
            end = start + timedelta(days=days)
            n = (m.periods if m else 0) + 1
            tx.create(
                period_path,
                {
                    "n": n,
                    "starts_at": start,
                    "ends_at": end,
                    "payment_id": payment_id,
                    "reference": reference,
                    "amount_kobo": amount_kobo,
                    "at": now,
                },
            )
            updated = Membership(
                uid=uid,
                member_since=m.member_since if m is not None and m.periods > 0 else now,
                paid_through=end,
                periods=n,
                last_payment_reference=reference,
                last_price_kobo=amount_kobo,
                reminder_for=None,
                updated_at=now,
            )
            tx.set(self.repos.memberships.path(uid), to_doc(updated))
            return updated

        updated = await self.repos.store.run_transaction(fn)
        if updated is not None:
            if updated.periods == 1:
                await self.notifier.notify_user(
                    uid,
                    "Welcome to Yummy Chops Plus",
                    f"Your benefits are on until {lagos_day(updated.paid_through)}.",
                    kind=Notice.PLUS,
                )
            else:
                await self.notifier.notify_user(
                    uid,
                    "Yummy Chops Plus renewed",
                    f"Your membership now runs until {lagos_day(updated.paid_through)}.",
                    kind=Notice.PLUS,
                )
        return updated

    # ------------------------------------------------------------------------------------------- the end
    async def on_money_back(self, payload: dict[str, Any]) -> None:
        """The money for a period is with the member again, from us or because their bank took it: what is left of that
        period ends, and one that comes after it starts earlier. For a part of the money they keep it."""
        payment_id = payload.get("payment_id")
        if payload.get("payment_purpose") != "plus" or not payment_id:
            return
        if not await self.payments.went_back(str(payment_id)):
            return
        uid, now = str(payload["customer_id"]), utcnow()
        path = self.repos.memberships.path(uid)
        period_path = f"{path}/periods/{payment_id}"

        async def fn(tx: Transaction) -> Membership | None:
            period, doc = await tx.get(period_path), await tx.get(path)
            if (
                period is None
            ):  # the news that it was paid is still on its way, and must not start it any more
                tx.create(period_path, {"payment_id": payment_id, "ended_at": now, "at": now})
                return None
            if period.get("ended_at") is not None or doc is None:
                return None
            tx.update(period_path, {"ended_at": now})
            left = period["ends_at"] - max(period["starts_at"], now)
            if left <= timedelta(0):
                return None
            m = Membership.model_validate(doc)
            m = m.model_copy(update={"paid_through": m.paid_through - left, "updated_at": now})
            tx.set(path, to_doc(m))
            return m

        shorter = await self.repos.store.run_transaction(fn)
        if shorter is None:
            return
        words = (
            "Yummy Chops Plus has ended",
            "The money for it went back to you, so its benefits have ended.",
        )
        if membership_active(shorter, now):
            words = (
                "Your Yummy Chops Plus ends earlier",
                f"The money for one period went back to you. Your membership now runs until {lagos_day(shorter.paid_through)}.",
            )
        await self.notifier.notify_user(uid, *words, kind=Notice.PLUS, once=f"plus:{payment_id}:ended")

    async def remind_ending(self, now: datetime | None = None) -> int:
        """Daily job: tell members, once, that their membership ends soon. Returns how many were told."""
        plan = (await self.repos.get_pricing_config()).plus
        if not plan.enabled:
            return 0
        now = now or utcnow()
        ending = await self.repos.memberships.find(
            where=[
                ("paid_through", ">", now),
                ("paid_through", "<=", now + timedelta(hours=plan.reminder_hours)),
            ],
            limit=500,
        )
        reminded = 0
        for m in ending:
            if m.reminder_for == m.paid_through:
                continue
            await self.repos.memberships.update(m.uid, {"reminder_for": m.paid_through, "updated_at": now})
            await self.notifier.notify_user(
                m.uid,
                "Keep Yummy Chops Plus",
                f"Renew it in the app to keep it. Your benefits end on {lagos_day(m.paid_through)}.",
                kind=Notice.PLUS,
            )
            reminded += 1
        return reminded

    # ------------------------------------------------------------------------------------------- staff
    async def admin_stats(self, principal: Principal) -> dict[str, Any]:
        require(principal, Permission.ANALYTICS_READ)
        now = utcnow()
        active = await self.repos.memberships.find(where=[("paid_through", ">", now)], limit=5_000)
        active = [m for m in active if m.periods > 0]
        async with self.db.session() as s:
            revenue = await self.ledger.balance(s, "revenue:plus")
        return {
            "active_members": len(active),
            "ending_in_7_days": sum(1 for m in active if m.paid_through <= now + timedelta(days=7)),
            "revenue_kobo": revenue,
            "plan": await self.plan_view(),
        }


__all__ = ["MembershipService", "benefits_text"]
