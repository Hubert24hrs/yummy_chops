"""Command Centre operations: overview, analytics, configuration, roles, finance (settlements & payouts)."""

from __future__ import annotations

import re
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import and_, case, exists, func, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.models import (
    VOUCHER_CODE_PATTERN,
    Order,
    Restaurant,
    RestaurantStatus,
    RiderBank,
    RiderStatus,
    Voucher,
)
from ..domain.money import format_naira
from ..domain.notices import Notice
from ..domain.order_state import OrderStatus
from ..domain.pricing import PricingConfig, check_prices
from ..domain.reliability import acceptance_rate
from ..domain.watch import WAITING_FOR_RIDER, WATCHED
from ..domain.wording import account_news
from ..errors import Conflict, NotFound, ValidationFailed
from ..ledger import ledger as postings
from ..ledger.audit import AuditLog, what_changed
from ..ledger.db import Database
from ..ledger.ledger import LedgerService
from ..ledger.tables import (
    CommissionRecord,
    FinancialAccount,
    FinancialTransaction,
    LedgerEntry,
    PaymentRecord,
    RefundRecord,
    RestaurantSettlement,
    RiderPayout,
)
from ..repositories import Repositories, Transaction, to_doc
from ..security.rbac import (
    STAFF_ROLES,
    Permission,
    Principal,
    Role,
    require,
    require_restaurant,
    require_rider,
)
from .business import BankInput, BusinessService, suspend_branches_selling
from .dispatch import DispatchService
from .infra import IdentityAdmin
from .notices import Notifier
from .rider_records import RiderRecords
from .shop_records import ShopRecords
from .support import SupportService
from .switches import Switches
from .watch import OrderWatch

S = OrderStatus
LAGOS_OFFSET = timedelta(hours=1)
PRICING_PATH = "platform_configuration/pricing"  # the document Repositories.get_pricing_config reads
# What a shop's statement adds up: its earnings, refunds it bears, and shares it has had already by split payment.
SETTLEMENT_KINDS = ("order_settlement", "refund", "split_settled", "compensation")
UNPAID_SETTLEMENTS = ("pending", "approved")


def utcnow() -> datetime:
    return datetime.now(UTC)


def as_utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC) if moment.tzinfo else moment.replace(tzinfo=UTC)


def lagos_day_start(now: datetime) -> datetime:
    local = now + LAGOS_OFFSET
    return local.replace(hour=0, minute=0, second=0, microsecond=0) - LAGOS_OFFSET


class RolesInput(BaseModel):
    roles: list[Role] = Field(default_factory=list, max_length=10)
    restaurant_roles: dict[str, Literal["owner", "manager", "staff"]] = Field(default_factory=dict)


class SwitchInput(BaseModel):
    enabled: bool


class PromoCodeInput(BaseModel):
    """What the Command Centre may set on a promo code: not its use count, owner or origin."""

    description: str = Field(default="", max_length=300)
    kind: Literal["percent", "fixed"]
    value: int = Field(gt=0)  # bps for percent, kobo for fixed
    max_discount_kobo: int | None = Field(default=None, gt=0)
    target: Literal["subtotal", "delivery_fee"] = "subtotal"
    min_subtotal_kobo: int = Field(default=0, ge=0)
    funded_by: Literal["platform", "restaurant"] = "platform"
    restaurant_id: str | None = Field(default=None, max_length=64)
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    usage_limit: int | None = Field(default=None, gt=0)
    per_customer_limit: int = Field(default=1, gt=0)
    is_active: bool = True


class PayoutRequestInput(BaseModel):
    amount_kobo: int = Field(gt=0)


MIN_PAYOUT_KOBO = 100_000  # ₦1,000


class AnalyticsService:
    def __init__(self, repos: Repositories, records: ShopRecords) -> None:
        self.repos = repos
        self.records = records

    @staticmethod
    def summarise(orders: list[Order], days: int, now: datetime) -> dict[str, Any]:
        # Sold is sold, also when money goes back for it later: the shop's earnings are less by what it pays back.
        completed = [o for o in orders if o.completed_at or o.status in (S.COMPLETED, S.PARTIALLY_REFUNDED)]
        by_day: dict[str, dict[str, int]] = defaultdict(lambda: {"orders": 0, "gross_kobo": 0})
        items: Counter[str] = Counter()
        prep: list[int] = []
        for o in completed:
            day = (o.created_at + LAGOS_OFFSET).date().isoformat()
            by_day[day]["orders"] += 1
            by_day[day]["gross_kobo"] += o.breakdown.subtotal_kobo
            for ln in o.lines:
                items[ln.name] += ln.quantity
            if o.accepted_at and o.ready_at:
                prep.append(int((o.ready_at - o.accepted_at).total_seconds() // 60))
        series = []
        for i in range(days - 1, -1, -1):
            day = ((now + LAGOS_OFFSET) - timedelta(days=i)).date().isoformat()
            series.append({"date": day, **by_day.get(day, {"orders": 0, "gross_kobo": 0})})
        gross = sum(o.breakdown.subtotal_kobo for o in completed)
        with_goods = sum(1 for o in completed if o.lines)  # a package has no goods of ours in it
        return {
            "period_days": days,
            "orders_total": len(orders),
            "orders_completed": len(completed),
            "gross_sales_kobo": gross,
            "commission_kobo": sum(o.settlement.commission_kobo for o in completed),
            "net_earnings_kobo": sum(o.settlement.restaurant_earning_kobo for o in completed),
            "average_order_kobo": gross // with_goods if with_goods else 0,
            "avg_prep_minutes": round(sum(prep) / len(prep), 1) if prep else None,
            "top_items": [{"name": n, "quantity": q} for n, q in items.most_common(5)],
            "series": series,
        }

    async def restaurant(self, principal: Principal, restaurant_id: str, days: int = 14) -> dict[str, Any]:
        require_restaurant(principal, restaurant_id, "analytics")
        days = max(1, min(days, 90))
        now = utcnow()
        orders = await self.repos.orders.find(
            where=[("restaurant_id", "==", restaurant_id), ("created_at", ">=", now - timedelta(days=days))],
            limit=5000,
        )
        summary = self.summarise(orders, days, now)
        summary["forecast_next_7_days_orders"] = self.forecast([p["orders"] for p in summary["series"]])
        return {**summary, **await self.records.of(restaurant_id, days, orders)}

    @staticmethod
    def forecast(daily: list[int]) -> int:
        """Simple, explainable forecast: weighted moving average of the last 7 days × 7."""
        window = daily[-7:]
        if not window:
            return 0
        weights = list(range(1, len(window) + 1))
        avg = sum(v * w for v, w in zip(window, weights, strict=True)) / sum(weights)
        return round(avg * 7)


def _bank_view(bank: RiderBank | None) -> dict[str, Any] | None:
    """The rider's own view of their bank account: never the whole number."""
    if bank is None:
        return None
    return {
        "bank_code": bank.bank_code,
        "bank_name": bank.bank_name,
        "account_name": bank.account_name,
        "account_last4": bank.account_number[-4:],
    }


def _averages(orders: list[Order]) -> dict[str, float | None]:
    """How long the steps took today, in minutes; None when no order went through that step yet."""

    def mean(spans: list[tuple[datetime | None, datetime | None]]) -> float | None:
        minutes = [
            (b - a).total_seconds() / 60 for a, b in spans if a is not None and b is not None and b >= a
        ]
        return round(sum(minutes) / len(minutes), 1) if minutes else None

    return {
        "accept_minutes": mean([(o.submitted_at, o.accepted_at) for o in orders]),
        "prep_minutes": mean([(o.accepted_at, o.ready_at) for o in orders]),
        "find_rider_minutes": mean([(o.search_since, o.rider_assigned_at) for o in orders]),
        "delivery_minutes": mean([(o.submitted_at or o.created_at, o.delivered_at) for o in orders]),
    }


class AdminService:
    def __init__(
        self,
        *,
        repos: Repositories,
        db: Database,
        ledger: LedgerService,
        audit: AuditLog,
        identity: IdentityAdmin,
        analytics: AnalyticsService,
        records: ShopRecords,
        rider_records: RiderRecords,
        businesses: BusinessService,
        notifier: Notifier,
        switches: Switches,
        dispatch: DispatchService,
        watch: OrderWatch,
        support: SupportService,
    ) -> None:
        self.records = records
        self.rider_records = rider_records
        self.dispatch = dispatch
        self.watch = watch
        self.support = support
        self.notifier = notifier
        self.switches = switches
        self.repos = repos
        self.db = db
        self.ledger = ledger
        self.audit = audit
        self.identity = identity
        self.analytics = analytics
        self.businesses = businesses

    # ---------------------------------------------------------------- overview ------------------
    async def overview(self, principal: Principal) -> dict[str, Any]:
        require(principal, Permission.ORDERS_READ_ALL)
        now = utcnow()
        since = lagos_day_start(now)
        today = await self.repos.orders.find(where=[("created_at", ">=", since)], limit=10_000)
        today = [o for o in today if not o.is_leg]  # waybill rider jobs are part of their waybill
        status_counts = Counter(o.status.value for o in today)
        completed = [o for o in today if o.status in (S.COMPLETED, S.PARTIALLY_REFUNDED)]
        riders_online = await self.repos.riders.find(where=[("is_online", "==", True)], limit=5000)
        pending_apps = await self.repos.applications.find(where=[("status", "==", "submitted")], limit=500)
        tickets = await self.support.counts()
        # Whatever day they were placed: an order from last night that is still open is the one to look at.
        active = [
            o
            for o in await self.repos.orders.find(
                where=[("status", "in", [s.value for s in WATCHED])], limit=2000
            )
            if not o.is_leg
        ]
        waiting = sorted(
            (
                o
                for o in active
                if o.search_since is not None and o.rider_id is None and o.status in WAITING_FOR_RIDER
            ),
            key=lambda o: o.search_since or now,
        )
        sees_alerts = principal.can(Permission.SUPPORT_MANAGE) or principal.can(Permission.PAYMENTS_READ)
        alerts = await self.watch.alerts(principal) if sees_alerts else {"items": [], "counts": {}}
        stuck = [o for o in active if now - o.updated_at > timedelta(minutes=30)]
        async with self.db.session() as s:
            pending_refunds = await s.scalar(
                select(func.count()).select_from(RefundRecord).where(RefundRecord.status == "requested")
            )
            failed_refunds = await s.scalar(
                select(func.count())
                .select_from(RefundRecord)
                .where(RefundRecord.status.in_(("failed", "needs_attention")))
            )
            flagged = await s.scalar(
                select(func.count()).select_from(PaymentRecord).where(PaymentRecord.status == "flagged")
            )
            # An order's part of a mixed cart is no payment of its own.
            tried = await s.execute(
                select(PaymentRecord.status, func.count())
                .where(
                    PaymentRecord.created_at >= now - timedelta(hours=1), PaymentRecord.parent_id.is_(None)
                )
                .group_by(PaymentRecord.status)
            )
            payments = {status: number for status, number in tried}
        return {
            "as_of": now,
            "orders_today": len(today),
            "orders_by_status": dict(status_counts),
            "gmv_today_kobo": sum(o.breakdown.total_kobo for o in completed),
            "platform_revenue_today_kobo": sum(
                o.settlement.commission_kobo + o.breakdown.service_fee_kobo + o.breakdown.small_order_fee_kobo
                for o in completed
            ),
            "active_orders": len(active),
            "active_by_status": dict(Counter(o.status.value for o in active)),
            "alerts": alerts["items"][:20],
            "alert_counts": alerts["counts"],
            "waiting_for_rider": [
                {
                    "order_id": o.id,
                    "code": o.short_code,
                    "shop": o.restaurant_name,
                    "since": o.search_since,
                    "rounds": o.dispatch_attempts,
                }
                for o in waiting[:20]
            ],
            "averages_today": _averages(today),
            "stuck_orders": [
                {
                    "id": o.id,
                    "short_code": o.short_code,
                    "status": o.status.value,
                    "minutes_since_update": int((now - o.updated_at).total_seconds() // 60),
                }
                for o in stuck[:20]
            ],
            "riders_online": len(riders_online),
            "riders_busy": sum(1 for r in riders_online if r.active_order_ids),
            "pending_applications": len(pending_apps),
            "open_tickets": tickets["open"],
            "overdue_tickets": tickets["overdue"],
            "pending_refunds": int(pending_refunds or 0),
            "failed_refunds": int(failed_refunds or 0),
            "flagged_payments": int(flagged or 0),
            # Of the payments that were started in the last hour: many that fail are a payment provider in trouble.
            "payments_last_hour": {
                "started": sum(payments.values()),
                "paid": payments.get("succeeded", 0),
                "failed": payments.get("failed", 0),
            },
        }

    async def platform_analytics(self, principal: Principal, days: int = 14) -> dict[str, Any]:
        require(principal, Permission.ANALYTICS_READ)
        days = max(1, min(days, 90))
        now = utcnow()
        orders = await self.repos.orders.find(
            where=[("created_at", ">=", now - timedelta(days=days))], limit=10_000
        )
        orders = [o for o in orders if not o.is_leg]
        summary = AnalyticsService.summarise(orders, days, now)
        async with (
            self.db.session() as s
        ):  # what is left of it: a refund that the shop bears takes our commission back too
            summary["commission_kobo"] = await self.ledger.earned_on(
                s, "revenue:commission", [o.id for o in orders]
            )
        summary["acceptance_rate"] = acceptance_rate(orders)
        by_restaurant: Counter[str] = Counter()
        for o in orders:
            if o.status in (S.COMPLETED, S.PARTIALLY_REFUNDED) and o.lines:
                by_restaurant[o.restaurant_name] += o.breakdown.subtotal_kobo
        summary["top_restaurants"] = [{"name": n, "gross_kobo": v} for n, v in by_restaurant.most_common(5)]
        summary["forecast_next_7_days_orders"] = AnalyticsService.forecast(
            [p["orders"] for p in summary["series"]]
        )
        return summary

    # ---------------------------------------------------------------- entities ------------------
    async def list_restaurants(self, principal: Principal) -> list[dict[str, Any]]:
        """Every shop, with how it did lately (as of last night)."""
        require(principal, Permission.RESTAURANTS_MANAGE)
        kept = await self.records.kept()
        return [
            {**shop.model_dump(mode="json"), "reliability": kept.get(shop.id)}
            for shop in await self.repos.restaurants.find(limit=1000)
        ]

    async def set_restaurant_status(
        self, principal: Principal, restaurant_id: str, status: RestaurantStatus, reason: str
    ) -> None:
        require(principal, Permission.RESTAURANTS_MANAGE)
        shop = await self.repos.restaurants.get(restaurant_id)
        if shop is None:
            raise NotFound("Shop not found")
        await self.repos.restaurants.update(restaurant_id, {"status": status.value})
        stopped = (
            await suspend_branches_selling(self.repos, restaurant_id)
            if status == RestaurantStatus.SUSPENDED
            else []
        )
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="restaurant.status_changed",
            resource_type="restaurant",
            resource_id=restaurant_id,
            details={"status": status.value, "reason": reason, "branches_suspended": stopped},
        )
        branches = await self.repos.restaurants.get_many(stopped)
        for each, was in ((shop, shop.status.value), *((b, "active") for b in branches.values())):
            if words := account_news(status.value, was, shop=each.name):
                await self.notifier.notify_restaurant(each.id, *words)

    async def set_commission(
        self, principal: Principal, restaurant_id: str, commission_bps: int | None, reason: str
    ) -> None:
        """The commission agreed with one shop (None: the one in the price settings, as for every other shop). It
        counts in all branches of a business, for orders priced from now on."""
        require(principal, Permission.CONFIG_WRITE)
        shop = await self.repos.restaurants.get(restaurant_id)
        if shop is None:
            raise NotFound("Shop not found")
        shops = [shop]
        if shop.business_id:
            shops = await self.repos.restaurants.find(
                where=[("business_id", "==", shop.business_id)], limit=100
            )
        for each in shops:
            await self.repos.restaurants.update(each.id, {"commission_bps": commission_bps})
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="restaurant.commission_changed",
            resource_type="restaurant",
            resource_id=restaurant_id,
            details={
                "from_bps": shop.commission_bps,
                "to_bps": commission_bps,
                "reason": reason,
                "shops": [each.id for each in shops],
            },
        )

    async def list_riders(self, principal: Principal) -> list[dict[str, Any]]:
        """Every rider, with how they did lately (as of last night)."""
        require(principal, Permission.RIDERS_MANAGE)
        kept = await self.rider_records.kept()
        checks = {k.uid: k.status for k in await self.repos.rider_kyc.find(limit=2000)}
        return [
            {
                **rider.model_dump(mode="json"),
                "record": kept.get(rider.uid),
                "kyc_status": checks.get(rider.uid),  # one that was turned down is "suspended" as well
            }
            for rider in await self.repos.riders.find(limit=2000)
        ]

    async def set_rider_status(
        self, principal: Principal, uid: str, status: RiderStatus, reason: str
    ) -> None:
        require(principal, Permission.RIDERS_MANAGE)
        rider = await self.repos.riders.get(uid)
        if rider is None:
            raise NotFound("Rider not found")
        if status == RiderStatus.ACTIVE:
            kyc = await self.repos.rider_kyc.get(uid)
            if kyc is not None and kyc.status == "rejected":
                raise Conflict(
                    "This rider's sign-up was turned down. They can sign up again in the rider app, and then you check "
                    "their ID card under Riders' ID cards."
                )
            if rider.status == RiderStatus.PENDING:
                raise Conflict(
                    "Check this rider's ID card first, under Riders' ID cards. Verifying it lets them go online."
                )
            # The end of a suspension is no check of their ID card. (Some rode before there were checks: they go on.)
            checked = kyc is None or kyc.status == "verified" or rider.suspended_from == RiderStatus.ACTIVE
            if rider.status == RiderStatus.SUSPENDED and not checked:
                status = RiderStatus.PENDING
        was = rider.suspended_from if rider.status == RiderStatus.SUSPENDED else rider.status
        changes: dict[str, Any] = {
            "status": status.value,
            "suspended_from": was.value if was and status == RiderStatus.SUSPENDED else None,
        }
        if status != RiderStatus.ACTIVE:
            changes["is_online"] = False
        await self.repos.riders.update(uid, changes)
        try:
            if status != RiderStatus.ACTIVE:  # the watch finishes this when it stops half-way
                because = "The rider was suspended"
                carries = await self.dispatch.stop_rider(uid, who=principal.uid, reason=because)
                await self.watch.rider_stopped(rider, carries)
        finally:
            await self.audit.record(
                actor_id=principal.uid,
                actor_roles=principal.audit_roles(),
                action="rider.status_changed",
                resource_type="rider",
                resource_id=uid,
                details={"status": status.value, "reason": reason},
            )
        if words := account_news(status.value, rider.status.value):
            await self.notifier.notify_user(uid, *words, kind=Notice.RIDER_KYC)

    async def set_roles(self, principal: Principal, uid: str, data: RolesInput) -> dict[str, Any]:
        require(principal, Permission.USERS_MANAGE_ROLES)
        if (
            uid == principal.uid
            and Role.SUPER_ADMIN.value in principal.roles
            and Role.SUPER_ADMIN not in data.roles
        ):
            raise ValidationFailed(
                "You can't stop being an administrator yourself. Another administrator can do that for you"
            )
        roles = sorted({r.value for r in data.roles})
        user: dict[str, Any] = {"roles": roles, "restaurant_roles": dict(data.restaurant_roles)}
        had = await self.identity.get_claims(uid)
        team = {r.value for r in STAFF_ROLES & set(data.roles)}
        # Only for a role that is new to them: taking one away must always work.
        new = team - {*(had.get("roles") or [])} or {*data.restaurant_roles} - {
            *(had.get("restaurant_roles") or {})
        }
        person = await self.identity.person(uid) if new else None
        if person is not None and person["email"] and not person["email_verified"]:
            raise ValidationFailed(
                "This address is not confirmed yet: somebody else may have typed it. They sign in at yummy247.com "
                'with Google, or choose "Forgot password?" once and use the link they get.'
            )
        if team:
            user["staff"] = True  # on the team's list
        await self.identity.set_claims(uid, roles, dict(data.restaurant_roles))
        await self.repos.upsert_user(uid, user)
        await self.businesses.follow_roles(uid, dict(data.restaurant_roles))
        await self.notifier.works_only_at(uid, data.restaurant_roles)
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="user.roles_set",
            resource_type="user",
            resource_id=uid,
            details={"roles": roles, "restaurant_roles": data.restaurant_roles},
        )
        return {"uid": uid, "roles": roles, "restaurant_roles": data.restaurant_roles}

    # ---------------------------------------------------------------- configuration ---------------
    async def get_pricing(self, principal: Principal) -> PricingConfig:
        require(principal, Permission.CONFIG_READ)
        return await self.repos.get_pricing_config()

    # ---------------------------------------------------------------- promo codes -----
    async def promo_codes(self, principal: Principal) -> list[Voucher]:
        """The codes the team made, those in use first. Customers' own reward vouchers are not among them."""
        require(principal, Permission.PROMOTIONS_MANAGE)
        found = await self.repos.vouchers.find(where=[("source", "==", "campaign")], limit=500)
        return sorted(found, key=lambda v: (not v.is_active, v.code))

    async def promo_code_shops(self, principal: Principal) -> list[dict[str, str]]:
        """The shops a code can be for: names only, as a marketing manager doesn't look after the shops themselves."""
        require(principal, Permission.PROMOTIONS_MANAGE)
        shops = await self.repos.restaurants.find(limit=1000)
        return sorted(
            ({"id": r.id, "name": r.name, "area": r.area} for r in shops), key=lambda s: s["name"].casefold()
        )

    async def save_promo_code(self, principal: Principal, code: str, data: PromoCodeInput) -> Voucher:
        """Make a promo code or change it. How often it was used stays as it is, orders being made meanwhile too."""
        require(principal, Permission.PROMOTIONS_MANAGE)
        code = code.strip().upper()
        if not re.fullmatch(VOUCHER_CODE_PATTERN, code):
            raise ValidationFailed(
                "A code has 3 to 40 letters and numbers, without spaces (- and _ are fine)."
            )
        if data.kind == "percent" and data.value > 10_000:
            raise ValidationFailed("A discount can be at most 100%.")
        if data.starts_at and data.ends_at and data.ends_at <= data.starts_at:
            raise ValidationFailed("This code would end before it starts.")
        if data.funded_by == "restaurant" and not data.restaurant_id:
            raise ValidationFailed("A code the shop pays for needs the shop.")
        if data.restaurant_id and await self.repos.restaurants.get(data.restaurant_id) is None:
            raise ValidationFailed("There is no shop with that id.")

        async def fn(tx: Transaction) -> tuple[Voucher | None, Voucher]:
            doc = await tx.get(f"vouchers/{code}")
            existing = Voucher.model_validate(doc) if doc else None
            if existing is not None and (existing.customer_id or existing.source != "campaign"):
                raise Conflict("That code is a customer's personal voucher. Choose another code.")
            saved = Voucher(**data.model_dump(), code=code, used_count=existing.used_count if existing else 0)
            tx.set(f"vouchers/{code}", to_doc(saved))
            return existing, saved

        before, voucher = await self.repos.store.run_transaction(fn)
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="voucher.saved",
            resource_type="voucher",
            resource_id=voucher.code,
            details={
                **voucher.model_dump(mode="json"),
                **({"changes": what_changed(before, voucher)} if before else {}),
            },
        )
        return voucher

    async def update_pricing(self, principal: Principal, cfg: PricingConfig) -> PricingConfig:
        """Publish new prices. The page sends back the version it loaded: if someone else has published since,
        saving would silently undo their change, so it is refused and the page must be reloaded."""
        require(principal, Permission.CONFIG_WRITE)
        check_prices(cfg)

        async def fn(tx: Transaction) -> tuple[PricingConfig, PricingConfig]:
            doc = await tx.get(PRICING_PATH)
            current = PricingConfig.model_validate(doc) if doc else PricingConfig()
            if cfg.version != current.version:
                raise Conflict(
                    "The pricing was changed after you opened this page. Reload it and make your changes again.",
                    details={"your_version": cfg.version, "current_version": current.version},
                )
            new_cfg = cfg.model_copy(update={"version": current.version + 1})
            tx.set(PRICING_PATH, to_doc(new_cfg))
            return current, new_cfg

        before, new_cfg = await self.repos.store.run_transaction(fn)
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="config.pricing_updated",
            resource_type="config",
            resource_id="pricing",
            details={
                "from_version": new_cfg.version - 1,
                "to_version": new_cfg.version,
                "changes": what_changed(before, new_cfg),
                "config": new_cfg.model_dump(mode="json"),
            },
        )
        return new_cfg

    async def set_switch(self, principal: Principal, key: str, data: SwitchInput) -> dict[str, Any]:
        require(principal, Permission.FLAGS_WRITE)
        changed = await self.switches.set(key, data.enabled, principal.uid)
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="flag.set",
            resource_type="feature_flag",
            resource_id=key,
            details=data.model_dump(),
        )
        return changed

    # ---------------------------------------------------------------- finance ----------------------
    async def ledger_overview(self, principal: Principal) -> dict[str, Any]:
        require(principal, Permission.LEDGER_READ)
        async with self.db.session() as s:
            return {
                "trial_balance": await self.ledger.trial_balance(s),
                "accounts": await self.ledger.balances(s),
            }

    async def order_ledger(self, principal: Principal, order_id: str) -> list[dict[str, Any]]:
        require(principal, Permission.LEDGER_READ)
        async with self.db.session() as s:
            return await self.ledger.entries_for_order(s, order_id)

    async def generate_settlements(
        self, principal: Principal, period_start: datetime | None, period_end: datetime
    ) -> list[dict[str, Any]]:
        """Statements of what each shop is owed for a period (period_end is not included, so the next period
        starts where this one ends). Without a `period_start`, each shop's statement starts where its last one ended:
        no day is left out, and none is on two of them. A statement never asks Finance to pay more than the shop is owed
        now:

        - a share the shop has had already by split payment counts against its earnings;
        - what its other unpaid statements promise is taken off first, and money it owes back (a refunded split
          order, a refund it bears) is taken out of what it earns next, once;
        - days that are on one of the shop's statements already are not put on another. So the period must be over:
          what a shop earned after the statement was made would never come on one."""
        require(principal, Permission.SETTLEMENTS_MANAGE)
        period_start, period_end = as_utc(period_start) if period_start else None, as_utc(period_end)
        if period_start and period_end <= period_start:
            raise ValidationFailed("The period must end after it starts")
        if period_end > utcnow():
            raise ValidationFailed(
                "This period is not over yet. End it yesterday or earlier: what shops sell today goes on the next statement"
            )
        created: list[dict[str, Any]] = []
        async with self.db.transaction() as s:
            last = (
                select(
                    RestaurantSettlement.restaurant_id.label("shop"),
                    func.max(RestaurantSettlement.period_end).label("end"),
                )
                .group_by(RestaurantSettlement.restaurant_id)
                .subquery()
            )
            at = FinancialTransaction.created_at
            rows = (
                await s.execute(
                    select(
                        FinancialAccount.owner_id,
                        LedgerEntry.direction,
                        func.sum(LedgerEntry.amount_kobo),
                        func.count(func.distinct(FinancialTransaction.order_id)),
                        func.min(at),
                        last.c.end,
                    )
                    .join(LedgerEntry, LedgerEntry.account_id == FinancialAccount.id)
                    .join(FinancialTransaction, FinancialTransaction.id == LedgerEntry.transaction_id)
                    .outerjoin(last, last.c.shop == FinancialAccount.owner_id)
                    .where(
                        FinancialAccount.owner_type == "restaurant",
                        FinancialTransaction.kind.in_(SETTLEMENT_KINDS),
                        at >= period_start if period_start else or_(last.c.end.is_(None), at >= last.c.end),
                        at < period_end,
                    )
                    .group_by(FinancialAccount.owner_id, LedgerEntry.direction, last.c.end)
                )
            ).all()
            totals: dict[str, dict[str, int]] = defaultdict(lambda: {"credit": 0, "debit": 0, "orders": 0})
            starts: dict[str, datetime] = {}
            for owner_id, direction, amount, orders, first, ended in rows:
                totals[owner_id][direction] += int(amount or 0)
                if direction == "credit":
                    totals[owner_id]["orders"] = int(orders or 0)
                # A shop's first statement starts with the day on which it first earned something.
                start = period_start or (as_utc(ended) if ended else lagos_day_start(as_utc(first)))
                starts[owner_id] = min(start, starts.get(owner_id, start))
            for restaurant_id, t in sorted(totals.items()):
                start, account = starts[restaurant_id], f"liability:restaurant:{restaurant_id}"
                # Two people who make them at the same moment come one after the other: no day is on two statements.
                await self.ledger.lock_account(s, account)
                overlaps = await s.scalar(
                    select(RestaurantSettlement.id)
                    .where(
                        RestaurantSettlement.restaurant_id == restaurant_id,
                        RestaurantSettlement.period_start < period_end,
                        RestaurantSettlement.period_end > start,
                    )
                    .limit(1)
                )
                if overlaps:
                    continue
                commission = await s.scalar(
                    select(func.coalesce(func.sum(CommissionRecord.commission_kobo), 0)).where(
                        CommissionRecord.restaurant_id == restaurant_id,
                        CommissionRecord.created_at >= start,
                        CommissionRecord.created_at < period_end,
                    )
                )
                owed = await self.ledger.balance(s, account)
                promised = await s.scalar(
                    select(func.coalesce(func.sum(RestaurantSettlement.net_kobo), 0)).where(
                        RestaurantSettlement.restaurant_id == restaurant_id,
                        RestaurantSettlement.status.in_(UNPAID_SETTLEMENTS),
                        RestaurantSettlement.net_kobo > 0,
                    )
                )
                # Everything it is owed and was not promised yet, but what it earned on days without a statement (since
                # this period, as a rule) waits for theirs. When those days only took from it, the money is taken now:
                # it was counted in `owed`, and is not taken again on their statement, which starts from `owed` too.
                later = await self._on_no_statement_yet(s, restaurant_id, start, period_end)
                net = owed - int(promised or 0) - max(later, 0)
                row = RestaurantSettlement(
                    id=str(uuid.uuid4()),
                    restaurant_id=restaurant_id,
                    period_start=start,
                    period_end=period_end,
                    orders_count=t["orders"],
                    gross_kobo=t["credit"] + int(commission or 0),
                    commission_kobo=int(commission or 0),
                    adjustments_kobo=net - t["credit"],  # gross - commission + adjustments = net
                    net_kobo=net,
                    status="pending",
                )
                s.add(row)
                created.append(
                    {"id": row.id, "restaurant_id": restaurant_id, "net_kobo": net, "orders": t["orders"]}
                )
            AuditLog.add(
                s,
                actor_id=principal.uid,
                actor_roles=principal.audit_roles(),
                action="settlements.generated",
                resource_type="settlement",
                resource_id=f"{period_start.isoformat() if period_start else ''}..{period_end.isoformat()}",
                details={"count": len(created)},
            )
        return created

    async def _on_no_statement_yet(
        self, s: AsyncSession, restaurant_id: str, start: datetime, end: datetime
    ) -> int:
        """What a shop earned, less what was taken from it, on the days outside this period that are on none of its
        statements."""
        at = FinancialTransaction.created_at
        has_one = exists().where(
            RestaurantSettlement.restaurant_id == restaurant_id,
            RestaurantSettlement.period_start <= at,
            RestaurantSettlement.period_end > at,
        )
        signed = case(
            (LedgerEntry.direction == "credit", LedgerEntry.amount_kobo), else_=-LedgerEntry.amount_kobo
        )
        total = await s.scalar(
            select(func.coalesce(func.sum(signed), 0))
            .select_from(LedgerEntry)
            .join(FinancialAccount, FinancialAccount.id == LedgerEntry.account_id)
            .join(FinancialTransaction, FinancialTransaction.id == LedgerEntry.transaction_id)
            .where(
                FinancialAccount.owner_type == "restaurant",
                FinancialAccount.owner_id == restaurant_id,
                FinancialTransaction.kind.in_(SETTLEMENT_KINDS),
                or_(at < start, at >= end),
                ~has_one,
            )
        )
        return int(total or 0)

    async def list_settlements(
        self, principal: Principal, restaurant_id: str | None = None
    ) -> list[dict[str, Any]]:
        if restaurant_id and principal.can_on_restaurant(restaurant_id, "finance"):
            pass
        else:
            require(principal, Permission.SETTLEMENTS_MANAGE)
        stmt = select(RestaurantSettlement).order_by(
            RestaurantSettlement.period_end.desc(), RestaurantSettlement.id
        )
        if restaurant_id:
            stmt = stmt.where(RestaurantSettlement.restaurant_id == restaurant_id)
        to_pay = and_(RestaurantSettlement.status.in_(UNPAID_SETTLEMENTS), RestaurantSettlement.net_kobo > 0)
        async with self.db.session() as s:
            waiting = list(await s.scalars(stmt.where(to_pay).limit(2000)))  # however old they are
            rows = [*waiting, *await s.scalars(stmt.where(not_(to_pay)).limit(200))]
            account = "liability:restaurant:"
            left = {
                a["account"].removeprefix(account): int(a["balance_kobo"])
                for a in await self.ledger.balances(s, account + (restaurant_id or ""))
            }
        rows.sort(key=lambda r: as_utc(r.period_end), reverse=True)
        # What to transfer now: less than the statement says when the shop has had to give something back since.
        pay_now: dict[str, int] = {}
        for r in reversed(waiting):
            pay_now[r.id] = max(0, min(r.net_kobo, left.get(r.restaurant_id, 0)))
            left[r.restaurant_id] = left.get(r.restaurant_id, 0) - pay_now[r.id]
        # Whom to pay: the shop, and its business's bank account as far as it is kept here (Paystack has the full number).
        shops = await self.repos.restaurants.get_many(sorted({r.restaurant_id for r in rows}))
        businesses = await self.repos.businesses.get_many(
            sorted({shop.business_id for shop in shops.values() if shop.business_id})
        )

        def bank(shop: Restaurant | None) -> dict[str, Any] | None:
            business = businesses.get(shop.business_id) if shop and shop.business_id else None
            if business is None or not business.settlement_account_last4:
                return None
            return {
                "bank_name": business.settlement_bank_name,
                "account_name": business.settlement_account_name,
                "account_last4": business.settlement_account_last4,
            }

        return [
            {
                "id": r.id,
                "restaurant_id": r.restaurant_id,
                "restaurant_name": shops[r.restaurant_id].name if r.restaurant_id in shops else None,
                "bank": bank(shops.get(r.restaurant_id)),
                "period_start": r.period_start,
                "period_end": r.period_end,
                "orders_count": r.orders_count,
                "gross_kobo": r.gross_kobo,
                "commission_kobo": r.commission_kobo,
                "adjustments_kobo": r.adjustments_kobo,
                "net_kobo": r.net_kobo,
                "payable_kobo": pay_now.get(r.id),
                "status": r.status,
                "payout_reference": r.payout_reference,
                "paid_at": r.paid_at,
            }
            for r in rows
        ]

    async def mark_settlement_paid(
        self, principal: Principal, settlement_id: str, bank_reference: str, amount_kobo: int | None = None
    ) -> dict[str, Any]:
        """Finance has transferred the money of a statement: all of it, or `amount_kobo` when the shop is owed less by now
        (`payable_kobo` in the list). What is not paid is no longer promised by this statement: as far as the shop is
        still owed it, it comes with the next one."""
        require(principal, Permission.PAYOUTS_APPROVE)
        async with self.db.transaction() as s:
            row = await s.get(RestaurantSettlement, settlement_id, with_for_update=True)
            if row is None:
                raise NotFound("Settlement not found")
            if row.status == "paid":
                if bank_reference != row.payout_reference:  # somebody else was faster, or did it days ago
                    raise Conflict(
                        f"This statement is already paid, with the reference {row.payout_reference}. "
                        "Don't send the money again",
                        details={"reference": row.payout_reference},
                    )
                return {"id": row.id, "status": row.status}
            if row.net_kobo > 0:
                # The statement was right when it was made; a refund the shop bears, or a share it has had by
                # split payment since, may have lowered what it is owed. Never pay out more than that.
                account = f"liability:restaurant:{row.restaurant_id}"
                await self.ledger.lock_account(s, account)
                owed, pays = await self.ledger.balance(s, account), row.net_kobo
                if amount_kobo is not None:
                    pays = amount_kobo
                    if pays > row.net_kobo:
                        raise ValidationFailed(
                            f"This statement is for {format_naira(row.net_kobo)}, not more",
                            details={"net_kobo": row.net_kobo},
                        )
                if pays > owed:
                    raise ValidationFailed(
                        f"The shop is owed less than that by now: {format_naira(max(owed, 0))}. Nothing was marked as paid",
                        details={"net_kobo": row.net_kobo, "owed_kobo": owed},
                    )
                row.adjustments_kobo -= row.net_kobo - pays
                row.net_kobo = pays
                came_back = await self._came_back(s, row.id)
                if bank_reference in came_back:  # also a page that sends its old answer once more
                    raise Conflict(
                        f"The transfer {bank_reference} came back from the bank. Give the reference of the new one"
                    )
                await self.ledger.post(
                    s,
                    kind="restaurant_payout",
                    idempotency_key=f"settlement:{row.id}:paid"
                    + (f":{len(came_back) + 1}" if came_back else ""),
                    postings=postings.payout_made("restaurant", row.restaurant_id, row.net_kobo),
                    created_by=principal.uid,
                    reference=bank_reference,
                    description=f"Settlement {row.id}",
                )
            row.status = "paid"
            row.payout_reference = bank_reference
            row.paid_at = utcnow()
            row.approved_by = principal.uid
            AuditLog.add(
                s,
                actor_id=principal.uid,
                actor_roles=principal.audit_roles(),
                action="settlement.paid",
                resource_type="settlement",
                resource_id=row.id,
                details={"net_kobo": row.net_kobo, "reference": bank_reference},
            )
            return {"id": row.id, "status": row.status}

    async def _came_back(self, s: AsyncSession, settlement_id: str) -> list[str | None]:
        """The transfers of a statement that the bank sent back, by their references. Asked with the statement locked."""
        key = FinancialTransaction.idempotency_key
        rows = await s.scalars(
            select(FinancialTransaction.reference).where(
                key.startswith(f"settlement:{settlement_id}:returned:", autoescape=True)
            )
        )
        return list(rows)

    async def settlement_returned(
        self, principal: Principal, settlement_id: str, note: str, bank_reference: str | None = None
    ) -> dict[str, Any]:
        """The bank sent the money of a statement back that is marked as paid (a wrong or a closed account): the shop is
        owed it again, and the statement waits to be paid again. `bank_reference`: the transfer that they mean."""
        require(principal, Permission.PAYOUTS_APPROVE)
        async with self.db.transaction() as s:
            row = await s.get(RestaurantSettlement, settlement_id, with_for_update=True)
            if row is None:
                raise NotFound("Settlement not found")
            came_back = await self._came_back(s, row.id)
            if row.status in UNPAID_SETTLEMENTS and came_back:  # pressed twice
                return {"id": row.id, "status": row.status}
            if row.status != "paid" or row.net_kobo <= 0:
                raise Conflict("No money was sent for this statement, so none can come back")
            if bank_reference and bank_reference != row.payout_reference:
                raise Conflict(
                    f"This statement was paid again since then, with the reference {row.payout_reference}. "
                    f"That {bank_reference} came back is on our books already."
                )
            await self.ledger.post(
                s,
                kind="payout_returned",
                idempotency_key=f"settlement:{row.id}:returned:{len(came_back) + 1}",
                postings=postings.payout_returned("restaurant", row.restaurant_id, row.net_kobo),
                created_by=principal.uid,
                reference=row.payout_reference,
                description=f"Settlement {row.id} came back from the bank",
            )
            AuditLog.add(
                s,
                actor_id=principal.uid,
                actor_roles=principal.audit_roles(),
                action="settlement.returned",
                resource_type="settlement",
                resource_id=row.id,
                details={"net_kobo": row.net_kobo, "reference": row.payout_reference, "note": note},
            )
            row.status = "pending"
            row.payout_reference = row.paid_at = row.approved_by = None
            done, amount, shop_id = {"id": row.id, "status": row.status}, row.net_kobo, row.restaurant_id
        shop = await self.repos.restaurants.get(shop_id)
        business = await self.repos.businesses.get(shop.business_id) if shop and shop.business_id else None
        if shop is not None and business is not None:
            await self.notifier.notify_user(
                business.owner_uid,
                "A payment to you came back",
                f"The bank did not take our payment of {format_naira(amount)} for {shop.name} and sent it back to us. "
                "Check your bank account on the Business page, then we send it again.",
                {"business_id": business.id, "restaurant_id": shop.id},
                kind=Notice.BUSINESS,
            )
        return done

    # ---------------------------------------------------------------- rider earnings & payouts -----
    async def rider_earnings(self, principal: Principal) -> dict[str, Any]:
        require_rider(principal)
        account = f"liability:rider:{principal.uid}"
        async with self.db.session() as s:
            balance = await self.ledger.balance(s, account)
            pending = await s.scalar(
                select(func.coalesce(func.sum(RiderPayout.amount_kobo), 0)).where(
                    RiderPayout.rider_id == principal.uid, RiderPayout.status.in_(("requested", "approved"))
                )
            )
            payouts = (
                (
                    await s.execute(
                        select(RiderPayout)
                        .where(RiderPayout.rider_id == principal.uid)
                        .order_by(RiderPayout.requested_at.desc())
                        .limit(20)
                    )
                )
                .scalars()
                .all()
            )
            last_week = await self.ledger.credited_since(s, account, utcnow() - timedelta(days=7))
        profile = await self.repos.riders.get(principal.uid)
        bank = await self.repos.rider_banks.get(principal.uid)
        return {
            "balance_kobo": balance,
            "pending_payouts_kobo": int(pending or 0),
            "available_kobo": max(0, balance - int(pending or 0)),
            "deliveries_completed": profile.completed_deliveries if profile else 0,
            "earned_last_7_days_kobo": last_week,
            "bank": _bank_view(bank),
            "payouts": [
                {
                    "id": p.id,
                    "amount_kobo": p.amount_kobo,
                    "status": p.status,
                    "requested_at": p.requested_at,
                    "paid_at": p.paid_at,
                    "bank_name": p.bank_name,
                    "account_last4": p.account_number[-4:] if p.account_number else None,
                }
                for p in payouts
            ],
        }

    async def set_rider_bank(self, principal: Principal, data: BankInput) -> dict[str, Any]:
        """The bank account a rider's withdrawals are paid into. Withdrawals already asked for keep the account they
        were asked with."""
        require_rider(principal)
        rider = await self.repos.riders.get(principal.uid)
        if rider is None:
            raise NotFound("Rider profile not found")
        before = await self.repos.rider_banks.get(principal.uid)
        bank_name, account_name = await self.businesses.check_account(data, sandbox_name=rider.name)
        bank = RiderBank(
            uid=principal.uid,
            bank_code=data.bank_code,
            bank_name=bank_name,
            account_number=data.account_number,
            account_name=account_name,
            updated_at=utcnow(),
        )
        await self.repos.rider_banks.save(bank)
        last4 = data.account_number[-4:]
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="rider.bank_set",
            resource_type="rider",
            resource_id=principal.uid,
            details={"bank": bank_name, "account_name": account_name, "account_last4": last4},
        )
        await self.notifier.notify_user(  # so a change the rider did not make is noticed at once
            principal.uid,
            "Bank account changed" if before else "Bank account added",
            f"Your withdrawals are now paid into {bank_name}, account ending {last4} ({account_name}). "
            "If you did not do this, contact support straight away.",
            kind=Notice.RIDER_BANK,
        )
        return _bank_view(bank) or {}

    async def request_rider_payout(
        self, principal: Principal, amount_kobo: int, idempotency_key: str
    ) -> dict[str, Any]:
        require_rider(principal)
        if amount_kobo < MIN_PAYOUT_KOBO:
            raise ValidationFailed("Minimum withdrawal is ₦1,000")
        bank = await self.repos.rider_banks.get(principal.uid)
        if bank is None:
            raise ValidationFailed(
                "Add the bank account to pay you into first, under Earnings in the rider app. "
                "If you cannot see it there, update the app.",
                details={"bank_required": True},
            )
        account = postings.rider_account(principal.uid)
        async with self.db.transaction() as s:
            existing = await s.scalar(
                select(RiderPayout).where(RiderPayout.idempotency_key == f"{principal.uid}:{idempotency_key}")
            )
            if existing:
                return {"id": existing.id, "status": existing.status, "amount_kobo": existing.amount_kobo}
            # Checked under the account lock: two requests sent at once cannot both count the same balance.
            await self.ledger.lock_account(s, account)
            balance = await self.ledger.balance(s, account)
            pending = await s.scalar(
                select(func.coalesce(func.sum(RiderPayout.amount_kobo), 0)).where(
                    RiderPayout.rider_id == principal.uid, RiderPayout.status.in_(("requested", "approved"))
                )
            )
            available = max(0, balance - int(pending or 0))
            if amount_kobo > available:
                raise ValidationFailed(
                    "Amount exceeds your available balance", details={"available_kobo": available}
                )
            row = RiderPayout(
                rider_id=principal.uid,
                amount_kobo=amount_kobo,
                bank_name=bank.bank_name[:80],
                account_number=bank.account_number,
                account_name=bank.account_name[:120],
                idempotency_key=f"{principal.uid}:{idempotency_key}",
            )
            s.add(row)
            await s.flush()
            return {"id": row.id, "status": row.status, "amount_kobo": row.amount_kobo}

    async def list_rider_payouts(
        self, principal: Principal, status: str | None = None
    ) -> list[dict[str, Any]]:
        require(principal, Permission.PAYOUTS_APPROVE)
        asked = RiderPayout.requested_at
        # Whoever has waited longest comes first; of those that are done, the newest.
        stmt = select(RiderPayout).order_by(asked if status == "requested" else asked.desc()).limit(300)
        if status:
            stmt = stmt.where(RiderPayout.status == status)
        async with self.db.session() as s:
            rows = list((await s.execute(stmt)).scalars())
        riders = await self.repos.riders.get_many([p.rider_id for p in rows])
        return [
            {
                "id": p.id,
                "rider_id": p.rider_id,
                "rider_name": riders[p.rider_id].name if p.rider_id in riders else None,
                "rider_phone": riders[p.rider_id].phone if p.rider_id in riders else None,
                "amount_kobo": p.amount_kobo,
                "bank_name": p.bank_name,
                "account_number": p.account_number,
                "account_name": p.account_name,
                "status": p.status,
                "requested_at": p.requested_at,
                "decided_by": p.decided_by,
                "reference": p.reference,
            }
            for p in rows
        ]

    async def decide_rider_payout(
        self, principal: Principal, payout_id: str, *, approve: bool, bank_reference: str | None
    ) -> dict[str, Any]:
        require(principal, Permission.PAYOUTS_APPROVE)
        async with self.db.transaction() as s:
            row = await s.get(RiderPayout, payout_id, with_for_update=True)
            if row is None:
                raise NotFound("Payout not found")
            if row.status != "requested":
                done = f"paid, with the reference {row.reference}" if row.status == "paid" else "turned down"
                raise ValidationFailed(f"This withdrawal is already {done}")
            row.decided_by = principal.uid
            row.decided_at = utcnow()
            if approve:
                if not bank_reference:
                    raise ValidationFailed("A bank transfer reference is required to mark the payout as paid")
                await self.ledger.lock_account(s, postings.rider_account(row.rider_id))
                balance = await self.ledger.balance(s, f"liability:rider:{row.rider_id}")
                if row.amount_kobo > balance:
                    raise ValidationFailed(
                        "The rider is owed less than this withdrawal", details={"balance_kobo": balance}
                    )
                await self.ledger.post(
                    s,
                    kind="rider_payout",
                    idempotency_key=f"payout:{row.id}",
                    postings=postings.payout_made("rider", row.rider_id, row.amount_kobo),
                    created_by=principal.uid,
                    reference=bank_reference,
                    description=f"Rider payout {row.id}",
                )
                row.status = "paid"
                row.reference = bank_reference
                row.paid_at = utcnow()
            else:
                row.status = "rejected"
            AuditLog.add(
                s,
                actor_id=principal.uid,
                actor_roles=principal.audit_roles(),
                action=f"payout.{row.status}",
                resource_type="rider_payout",
                resource_id=row.id,
                details={"amount_kobo": row.amount_kobo, "reference": bank_reference},
            )
            amount, status, rider_id = format_naira(row.amount_kobo), row.status, row.rider_id
            where = (
                f" to {row.bank_name}, account ending {row.account_number[-4:]}" if row.account_number else ""
            )
        await self.notifier.notify_user(
            rider_id,
            "Withdrawal paid" if approve else "Withdrawal not paid",
            f"{amount} was sent{where}. Your bank may take a little while to show it."
            if approve
            else f"Your withdrawal of {amount} was not approved, and the money is back in your balance. "
            "Contact support to find out why.",
            {"payout_id": payout_id},
            kind=Notice.RIDER_PAYOUT,
        )
        return {"id": payout_id, "status": status}

    async def rider_payout_returned(self, principal: Principal, payout_id: str, note: str) -> dict[str, Any]:
        """The bank sent a withdrawal back that is marked as paid (a wrong or a closed account): the money is in the rider's
        balance again, and they ask for it again once their bank account is right."""
        require(principal, Permission.PAYOUTS_APPROVE)
        async with self.db.transaction() as s:
            row = await s.get(RiderPayout, payout_id, with_for_update=True)
            if row is None:
                raise NotFound("Payout not found")
            if row.status == "failed":
                return {"id": row.id, "status": row.status}
            if row.status != "paid":
                raise Conflict("No money was sent for this withdrawal, so none can come back")
            await self.ledger.post(
                s,
                kind="payout_returned",
                idempotency_key=f"payout:{row.id}:returned",
                postings=postings.payout_returned("rider", row.rider_id, row.amount_kobo),
                created_by=principal.uid,
                reference=row.reference,
                description=f"Rider payout {row.id} came back from the bank",
            )
            row.status = "failed"
            AuditLog.add(
                s,
                actor_id=principal.uid,
                actor_roles=principal.audit_roles(),
                action="payout.returned",
                resource_type="rider_payout",
                resource_id=row.id,
                details={"amount_kobo": row.amount_kobo, "reference": row.reference, "note": note},
            )
            amount, rider_id = format_naira(row.amount_kobo), row.rider_id
            account = f" (account ending {row.account_number[-4:]})" if row.account_number else ""
        await self.notifier.notify_user(
            rider_id,
            "Your withdrawal came back",
            f"The bank{account} sent {amount} back to us, and it is in your balance again. Check your bank account under "
            "Earnings, then ask for it again.",
            {"payout_id": payout_id},
            kind=Notice.RIDER_PAYOUT,
        )
        return {"id": payout_id, "status": "failed"}
