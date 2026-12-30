"""Append-only audit trail for privileged and financial actions."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel
from pydantic_core import to_jsonable_python
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..logging_setup import redact, request_id_var
from .db import Database
from .tables import AuditEvent, PaymentRecord, RefundRecord

MOST_CHANGES = 200


def what_changed(before: BaseModel, after: BaseModel) -> list[dict[str, Any]]:
    """What is different in a document of settings, one by one and by the name of each field, for whoever asks later who
    changed what: {"field": "refunds.rules.late_delivery.fees", "before": 0, "after": 50}. The members of a list that have
    an id are compared by it. A document's own version says nothing."""
    found: list[dict[str, Any]] = []

    def compare(at: str, old: Any, new: Any) -> None:
        if old == new:
            return
        a, b = _by_id(old), _by_id(new)
        if isinstance(a, Mapping) and isinstance(b, Mapping) and (a or b):
            for key in dict.fromkeys([*a, *b]):
                name = str(getattr(key, "value", key))
                compare(f"{at}.{name}" if at else name, a.get(key), b.get(key))
        else:
            found.append({"field": at, "before": old, "after": new})

    leave_out = {"version", "updated_at"}
    compare("", before.model_dump(exclude=leave_out), after.model_dump(exclude=leave_out))
    return to_jsonable_python(found[:MOST_CHANGES])  # type: ignore[no-any-return]


def _by_id(value: Any) -> Any:
    """A list of things that have an id as a mapping, anything else as it is."""
    if not isinstance(value, (list, tuple)) or not all(isinstance(v, Mapping) and "id" in v for v in value):
        return value
    return {str(v["id"]): v for v in value}


class AuditLog:
    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def add(
        session: AsyncSession,
        *,
        actor_id: str,
        actor_roles: list[str] | None,
        action: str,
        resource_type: str,
        resource_id: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        session.add(
            AuditEvent(
                occurred_at=datetime.now(UTC),
                actor_id=actor_id,
                actor_roles=sorted(actor_roles or []),
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                details=redact(details or {}),  # type: ignore[arg-type]
                request_id=request_id_var.get(),
            )
        )

    async def record(self, **kwargs: Any) -> None:
        async with self.db.transaction() as s:
            self.add(s, **kwargs)

    async def list(
        self,
        *,
        resource_type: str | None = None,
        resource_id: str | None = None,
        actor_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """The newest records first, of a time when one is given (`until` itself is not part of it). An order's come with those
        of its payments and refunds."""
        stmt = select(AuditEvent).order_by(AuditEvent.occurred_at.desc()).limit(min(limit, 500))
        kind, about = AuditEvent.resource_type, AuditEvent.resource_id
        if resource_type == "order" and resource_id:
            money = (("payment", PaymentRecord), ("refund", RefundRecord))
            its = [
                and_(kind == name, about.in_(select(table.id).where(table.order_id == resource_id)))
                for name, table in money
            ]
            stmt = stmt.where(or_(and_(kind == "order", about == resource_id), *its))
        else:
            if resource_type:
                stmt = stmt.where(kind == resource_type)
            if resource_id:
                stmt = stmt.where(about == resource_id)
        if actor_id:
            stmt = stmt.where(AuditEvent.actor_id == actor_id)
        if since:
            stmt = stmt.where(AuditEvent.occurred_at >= since)
        if until:
            stmt = stmt.where(AuditEvent.occurred_at < until)
        async with self.db.session() as s:
            rows = (await s.execute(stmt)).scalars().all()
        return [
            {
                "id": r.id,
                "occurred_at": r.occurred_at,
                "actor_id": r.actor_id,
                "actor_roles": r.actor_roles,
                "action": r.action,
                "resource_type": r.resource_type,
                "resource_id": r.resource_id,
                "details": r.details,
                "request_id": r.request_id,
            }
            for r in rows
        ]
