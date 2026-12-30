"""How shops are doing (docs/adr/0043-shop-and-rider-records.md; the rules are in domain/reliability.py): the figures a shop
sees of itself, its score for our team, the orders behind it, and leaving one out after looking into it."""

from __future__ import annotations

import logging
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..domain.models import NotCounted, Order, Restaurant, RestaurantStatus, ShopRecord
from ..domain.operations import ReliabilityRules
from ..domain.reliability import (
    AGAINST,
    against,
    figures,
    measured_prep_minutes,
    reached_the_shop,
    score,
    why_called_off,
)
from ..domain.support import is_complaint
from ..errors import NotFound, ValidationFailed
from ..ledger.audit import AuditLog
from ..repositories import Repositories, to_doc
from ..security.rbac import Permission, Principal, require
from .limits import OperationsLimits
from .payments import PaymentService

logger = logging.getLogger(__name__)

ORDERS_READ = 10_000  # of one shop, in the days that count
SHOWN = 200


def utcnow() -> datetime:
    return datetime.now(UTC)


class LeaveOut(BaseModel):
    """`excluded`: this order says nothing about the shop. Off again puts it back."""

    model_config = ConfigDict(str_strip_whitespace=True)
    excluded: bool
    reason: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _says_why(self) -> LeaveOut:
        if self.excluded and len(self.reason) < 3:
            raise ValueError("Say why this order should not count")
        return self


class ShopRecords:
    def __init__(
        self, repos: Repositories, payments: PaymentService, limits: OperationsLimits, audit: AuditLog
    ) -> None:
        self.repos = repos
        self.payments = payments
        self.limits = limits
        self.audit = audit

    # ============================================================================ the shop's own page
    async def of(self, shop_id: str, days: int, orders: list[Order]) -> dict[str, Any]:
        """The figures of a shop from these orders, with what customers said about it. Without a score: that one is for
        our team."""
        since = utcnow() - timedelta(days=days)
        rules = (await self.limits.get()).reliability
        shop = await self.repos.restaurants.get(shop_id)
        reviews = await self.repos.reviews.find(
            where=[("restaurant_id", "==", shop_id)], order_by=[("created_at", "desc")], limit=10
        )
        return {
            **figures(orders, rules, await self._paid_for(orders)),
            "late_tolerance_minutes": rules.late_tolerance_minutes,  # what "late" means here
            "net_earnings_kobo": await self.payments.earned_by_shop(shop_id, [o.id for o in orders]),
            "complaints": await self._complaints(shop_id, since, orders),
            "rating": shop.rating if shop else 0.0,
            "rating_count": shop.rating_count if shop else 0,
            "reviews": [
                {"stars": r.food_rating, "comment": r.comment, "at": r.created_at}
                for r in reviews
                if r.created_at is not None
            ],
        }

    # ============================================================================ our team
    async def record(
        self, principal: Principal, restaurant_id: str, days: int | None = None
    ) -> dict[str, Any]:
        """A shop's score as it is now, how it is made, and every order that counts against it."""
        require(principal, Permission.RESTAURANTS_MANAGE)
        shop = await self.repos.restaurants.get(restaurant_id)
        if shop is None:
            raise NotFound("Shop not found")
        rules = (await self.limits.get()).reliability
        if days is not None:
            rules = rules.model_copy(update={"days": max(1, min(days, 90))})
        orders = await self._orders(shop, rules)
        wrong = await self._paid_for(orders)
        numbers = figures(orders, rules, wrong)
        counted = []
        for order in sorted(orders, key=lambda o: o.created_at, reverse=True):
            why = against(order, rules, wrong) if reached_the_shop(order) else []
            if why or order.not_counted is not None:
                counted.append(
                    {
                        "order_id": order.id,
                        "code": order.short_code,
                        "at": order.created_at,
                        "why": why,
                        "text": [AGAINST[w] for w in why],
                        "reason": why_called_off(order),
                        "not_counted": order.not_counted,
                    }
                )
        return {
            "restaurant": {"id": shop.id, "name": shop.name, "status": shop.status.value},
            "days": rules.days,
            "figures": numbers,
            "reliability": score(numbers, shop.rating, shop.rating_count, rules),
            "rules": rules.model_dump(),
            "complaints": await self._complaints(shop.id, utcnow() - timedelta(days=rules.days), orders),
            "rating": shop.rating,
            "rating_count": shop.rating_count,
            "counted": counted[:SHOWN],
            "counted_total": len(counted),
        }

    async def leave_out(self, principal: Principal, order_id: str, data: LeaveOut) -> dict[str, Any]:
        """The shop says that it was not its fault, and somebody of us looked into it."""
        require(principal, Permission.RESTAURANTS_MANAGE)
        order = await self.repos.orders.get(order_id)
        if order is None:
            raise NotFound("Order not found")
        if not reached_the_shop(order):
            raise ValidationFailed("This order does not count for a shop")
        mark = (
            NotCounted(reason=data.reason, by=principal.uid, by_name=principal.name, at=utcnow())
            if data.excluded
            else None
        )
        await self.repos.orders.update(order_id, {"not_counted": to_doc(mark)})
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="order.left_out_of_score" if data.excluded else "order.counts_again",
            resource_type="order",
            resource_id=order_id,
            details={"restaurant_id": order.restaurant_id, "reason": data.reason or None},
        )
        shop = await self.repos.restaurants.get(order.restaurant_id)
        if shop is not None:
            await self.refresh(shop)
        return {"order_id": order_id, "not_counted": mark}

    # ============================================================================ kept for lists
    async def kept(self) -> dict[str, ShopRecord]:
        return {r.id: r for r in await self.repos.shop_records.find()}

    async def refresh(self, shop: Restaurant) -> ShopRecord:
        rules = (await self.limits.get()).reliability
        orders = await self._orders(shop, rules)
        numbers = figures(orders, rules, await self._paid_for(orders))
        found = score(numbers, shop.rating, shop.rating_count, rules)
        complaints = await self._complaints(shop.id, utcnow() - timedelta(days=rules.days), orders)
        record = ShopRecord(
            id=shop.id,
            score=found["score"],
            orders=found["orders"],
            acceptance_rate=numbers["acceptance_rate"],
            late_rate=numbers["late_rate"],
            correct_rate=numbers["correct_rate"],
            complaints=sum(complaints.values()),
            at=utcnow(),
        )
        await self.repos.shop_records.save(record)
        minutes = measured_prep_minutes(orders, rules)
        if minutes != shop.measured_prep_minutes:  # customers are told when to expect their order from it
            await self.repos.restaurants.update(shop.id, {"measured_prep_minutes": minutes})
        return record

    async def refresh_all(self) -> dict[str, int]:
        """Every night: the scores that the Command Centre lists, and that can move a shop down the customers' list, and
        how long each shop really needs."""
        done = 0
        for shop in await self.repos.restaurants.find(limit=5000):
            if shop.status == RestaurantStatus.PENDING:
                continue
            try:
                await self.refresh(shop)
                done += 1
            except Exception:  # one shop's odd order must not leave all the others with yesterday's figures
                logger.exception("shop record failed", extra={"extra_fields": {"restaurant_id": shop.id}})
        return {"shop_records": done}

    # ============================================================================ helpers
    async def _orders(self, shop: Restaurant, rules: ReliabilityRules) -> list[Order]:
        since = utcnow() - timedelta(days=rules.days)
        return await self.repos.orders.find(
            where=[("restaurant_id", "==", shop.id), ("created_at", ">=", since)],
            order_by=[("created_at", "desc")],
            limit=ORDERS_READ,
        )

    async def _paid_for(self, orders: list[Order]) -> set[str]:
        """The orders that the shop had to pay a refund for, once the customer had them."""
        return await self.payments.charged_to_shops([o.id for o in orders if o.completed_at is not None])

    async def _complaints(self, shop_id: str, since: datetime, orders: list[Order]) -> dict[str, int]:
        """What customers complained about. An order of these that our team left out says nothing about the shop."""
        left_out = {o.id for o in orders if o.not_counted is not None}
        tickets = await self.repos.tickets.find(
            where=[("restaurant_id", "==", shop_id), ("created_at", ">=", since)],
            order_by=[("created_at", "desc")],
            limit=2000,
        )
        counted = [t.category for t in tickets if is_complaint(t) and t.order_id not in left_out]
        return dict(Counter(counted).most_common())
