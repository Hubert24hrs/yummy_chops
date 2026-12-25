"""A photo at the door (docs/adr/0043-shop-and-rider-records.md): a rider may take one of what they handed over, for example
when a neighbour or the gateman received it. It helps when somebody asks later; the customer's code is needed all the same.

The rider, the customer and our team can see it. It is deleted after some weeks, and with the customer's account."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from ..domain.models import Order, ProofPhoto
from ..domain.order_state import OrderStatus
from ..errors import InvalidTransition, NotFound, ValidationFailed
from ..repositories import Repositories, Transaction, to_doc
from ..security.rbac import Permission, Principal
from .files import EXTENSIONS, FileStore, check_upload, read_upload

logger = logging.getLogger(__name__)

PHOTOS = {"image/jpeg", "image/png", "image/webp"}
KEPT = timedelta(days=60)
#: A photo taken at the door may arrive a little later, when the connection is back.
AFTERWARDS = timedelta(hours=1)
WITH_THE_RIDER = (OrderStatus.PICKED_UP, OrderStatus.IN_TRANSIT)


def utcnow() -> datetime:
    return datetime.now(UTC)


class Proofs:
    def __init__(self, repos: Repositories, files: FileStore) -> None:
        self.repos = repos
        self.files = files

    async def add(self, principal: Principal, order_id: str, data: str) -> dict[str, Any]:
        """The rider who has the order, or has just delivered it. A second photo takes the first one's place."""
        self._may_add(await self.repos.orders.get(order_id), principal.uid)
        raw = read_upload(data, "The photo could not be read")
        content_type = check_upload(raw, PHOTOS)
        now = utcnow()
        path = f"deliveries/{order_id}/{now:%Y%m%d%H%M%S%f}.{EXTENSIONS[content_type]}"
        await self.files.put(path, raw, content_type)

        async def fn(tx: Transaction) -> ProofPhoto | None:
            doc = await tx.get(f"orders/{order_id}")
            order = self._may_add(Order.model_validate(doc) if doc else None, principal.uid)
            photo = ProofPhoto(path=path, at=now)
            tx.update(f"orders/{order_id}", {"proof_photo": to_doc(photo)})
            return order.proof_photo

        try:
            before = await self.repos.store.run_transaction(fn)
        except Exception:
            await self.files.delete(path)
            raise
        if before is not None:
            await self.files.delete(before.path)
        return {"order_id": order_id, "photo_at": now}

    @staticmethod
    def _may_add(order: Order | None, uid: str) -> Order:
        if order is None or order.rider_id != uid:
            raise NotFound("Order not found")
        just_delivered = order.delivered_at is not None and order.delivered_at > utcnow() - AFTERWARDS
        if order.status not in WITH_THE_RIDER and not just_delivered:
            raise InvalidTransition(
                "You can add a photo while you have the order, or right after you delivered it"
            )
        return order

    async def read(self, principal: Principal, order_id: str) -> tuple[bytes, str]:
        """For the customer whose order it is, the rider who took it, and our team."""
        order = await self.repos.orders.get(order_id)
        theirs = order is not None and principal.uid in (order.customer_id, order.rider_id)
        if order is None or not (theirs or principal.can(Permission.ORDERS_READ_ALL)):
            raise NotFound("Order not found")
        if order.proof_photo is None:
            raise NotFound("There is no photo of this delivery")
        return await self.files.get(order.proof_photo.path)

    async def forget(self, order: Order) -> bool:
        """Its time is over, or the customer deleted their account."""
        if order.proof_photo is None:
            return False
        await self.files.delete(order.proof_photo.path)
        await self.repos.orders.update(order.id, {"proof_photo": None})
        return True

    async def remove_old(self) -> dict[str, int]:
        """Every night."""
        old = await self.repos.orders.find(
            where=[("proof_photo.at", "<", utcnow() - KEPT)], order_by=[("proof_photo.at", "asc")], limit=2000
        )
        removed = 0
        for order in old:
            try:
                removed += await self.forget(order)
            except Exception:  # tried again tomorrow
                logger.exception("photo not removed", extra={"extra_fields": {"order_id": order.id}})
        return {"delivery_photos_removed": removed}


__all__ = ["KEPT", "Proofs", "ValidationFailed"]
