"""How riders are doing (docs/adr/0043-shop-and-rider-records.md; the rules are in domain/rider_record.py): the figures a
rider sees of themselves, and for our team the jobs behind them."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from ..domain.models import DeliveryAssignment, Order, RiderProfile, RiderRecord, RiderStatus
from ..domain.pricing import ride_minutes
from ..domain.rider_record import figures, taken_at
from ..domain.support import about_the_rider
from ..errors import NotFound
from ..repositories import Repositories
from ..security.rbac import Permission, Principal, require, require_rider
from .limits import OperationsLimits

logger = logging.getLogger(__name__)

DAYS = 30
JOBS_READ = 3000  # of one rider, in the days that count


def utcnow() -> datetime:
    return datetime.now(UTC)


class RiderRecords:
    def __init__(self, repos: Repositories, limits: OperationsLimits) -> None:
        self.repos = repos
        self.limits = limits

    async def mine(self, principal: Principal, days: int = DAYS) -> dict[str, Any]:
        require_rider(principal)
        rider = await self.repos.riders.get(principal.uid)
        if rider is None:
            raise NotFound("Rider profile not found")
        jobs, orders = await self._read(rider.uid, days)
        return await self._figures(rider, jobs, orders, days)

    async def record(self, principal: Principal, uid: str, days: int = DAYS) -> dict[str, Any]:
        """For the team: the figures, and every job that this rider was asked to do or given."""
        require(principal, Permission.RIDERS_MANAGE)
        rider = await self.repos.riders.get(uid)
        if rider is None:
            raise NotFound("Rider not found")
        jobs, orders = await self._read(uid, days)
        latest = sorted(jobs, key=lambda j: j.offered_at, reverse=True)[:100]
        known = {o.id: o for o in orders}
        known |= await self.repos.orders.get_many([j.order_id for j in latest if j.order_id not in known])
        check = await self.repos.rider_kyc.get(uid)
        return {
            "rider": {
                "uid": rider.uid,
                "name": rider.name,
                "status": rider.status.value,
                "kyc_status": check.status if check else None,
            },
            **await self._figures(rider, jobs, orders, days),
            "jobs": [
                {
                    "id": job.id,
                    "order_id": job.order_id,
                    "code": known[job.order_id].short_code if job.order_id in known else None,
                    "shop": job.restaurant_name,
                    "status": job.status.value,
                    "unseen": job.unseen,  # ran out while their app was closed: not one that they missed
                    "offered_at": job.offered_at,
                    "accepted_at": taken_at(job),
                    "reason": job.decline_reason,
                    "ended_by": job.ended_by,
                }
                for job in latest
            ],
        }

    # ============================================================================ kept for the list
    async def kept(self) -> dict[str, RiderRecord]:
        return {r.id: r for r in await self.repos.rider_records.find()}

    async def refresh(self, rider: RiderProfile) -> RiderRecord:
        jobs, orders = await self._read(rider.uid, DAYS)
        found = await self._figures(rider, jobs, orders, DAYS)
        record = RiderRecord(id=rider.uid, at=utcnow(), **found)
        await self.repos.rider_records.save(record)
        return record

    async def refresh_all(self) -> dict[str, int]:
        """Every night, for the Command Centre's list."""
        done = 0
        for rider in await self.repos.riders.find(limit=5000):
            if rider.status == RiderStatus.PENDING:
                continue
            try:
                await self.refresh(rider)
                done += 1
            except Exception:  # one rider's odd job must not leave the others with old figures
                logger.exception("rider record failed", extra={"extra_fields": {"rider_id": rider.uid}})
        return {"rider_records": done}

    # ============================================================================ helpers
    async def _read(self, uid: str, days: int) -> tuple[list[DeliveryAssignment], list[Order]]:
        since = utcnow() - timedelta(days=days)
        jobs = await self.repos.assignments.find(
            where=[("rider_id", "==", uid), ("offered_at", ">=", since)],
            order_by=[("offered_at", "desc")],
            limit=JOBS_READ,
        )
        orders = await self.repos.orders.find(
            where=[("rider_id", "==", uid), ("created_at", ">=", since)],
            order_by=[("created_at", "desc")],
            limit=JOBS_READ,
        )
        return jobs, orders

    async def _figures(
        self, rider: RiderProfile, jobs: list[DeliveryAssignment], orders: list[Order], days: int
    ) -> dict[str, Any]:
        spare = timedelta(minutes=(await self.limits.get()).delivery.late_minutes)
        pricing = await self.repos.get_pricing_config()
        tickets = await self.repos.tickets.find(
            where=[("rider_id", "==", rider.uid), ("created_at", ">=", utcnow() - timedelta(days=days))],
            order_by=[("created_at", "desc")],
            limit=1000,
        )
        return {
            "days": days,
            **figures(jobs, orders, spare, lambda km: ride_minutes(km, pricing)),
            "complaints": sum(about_the_rider(t) for t in tickets),
            "rating": rider.rating,
            "rating_count": rider.rating_count,
        }
