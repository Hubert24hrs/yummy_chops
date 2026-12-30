"""Receipts (ADR-0019): a customer prints the receipt of an order they paid for, and it is then kept under
"My receipts" on every device they sign in to.

The receipt is built from the order (see `domain/receipts.py`); printing stores that document once per order,
under the customer's own profile, and counts further prints. No money moves here.
"""

from __future__ import annotations

from datetime import UTC, datetime

from ..domain.models import Order
from ..domain.receipts import Receipt, build_receipt, follow, is_paid, paid_by
from ..errors import Conflict, NotFound
from ..repositories import Repositories
from ..repositories.repos import TypedCollection
from ..security.rbac import Principal
from .payments import PaymentService


class OrderNotPaid(Conflict):
    code = "order_not_paid"


def utcnow() -> datetime:
    return datetime.now(UTC)


class ReceiptService:
    def __init__(self, repos: Repositories, payments: PaymentService) -> None:
        self.repos = repos
        self.payments = payments

    def _kept(self, uid: str) -> TypedCollection[Receipt]:
        return TypedCollection(self.repos.store, f"customer_profiles/{uid}/receipts", Receipt)

    async def _paid_order(self, principal: Principal, order_id: str) -> Order:
        order = await self.repos.orders.get(order_id)
        # Only the customer who placed the order has a receipt for it; rider jobs of a waybill are internal.
        if order is None or order.customer_id != principal.uid or order.is_leg:
            raise NotFound("Order not found")
        if not is_paid(order):
            raise OrderNotPaid(
                "This order has not been paid for yet, so there is no receipt",
                details={"payment_status": order.payment.status},
            )
        return order

    async def get(self, principal: Principal, order_id: str) -> Receipt:
        """The receipt to show: the kept one if the customer has printed it, else a fresh one (not kept yet)."""
        order = await self._paid_order(principal, order_id)
        kept = await self._kept(principal.uid).get(order_id)
        how = await self._paid_with(order)
        return follow(kept, order, how) if kept else build_receipt(order, utcnow(), how)

    async def _paid_with(self, order: Order) -> str:
        payments = await self.payments.payments_for_order(order.id)
        return paid_by(p["channel"] for p in payments if p["status"] == "succeeded")

    async def print(self, principal: Principal, order_id: str) -> Receipt:
        """The customer pressed PRINT: keep the receipt (once per order) and count the print."""
        order = await self._paid_order(principal, order_id)
        now = utcnow()
        kept = self._kept(principal.uid)
        before, how = await kept.get(order_id), await self._paid_with(order)
        receipt = follow(before, order, how) if before else build_receipt(order, now, how)
        receipt = receipt.model_copy(
            update={"saved": True, "printed_at": now, "print_count": receipt.print_count + 1}
        )
        await kept.save(receipt)
        return receipt

    async def list(self, principal: Principal, limit: int = 50) -> list[Receipt]:
        """My receipts, newest first, each for its order as it is now: something may have been refunded since."""
        kept = await self._kept(principal.uid).find(order_by=[("issued_at", "desc")], limit=min(limit, 100))
        orders = await self.repos.orders.get_many([receipt.order_id for receipt in kept])
        return [follow(r, orders[r.order_id]) if r.order_id in orders else r for r in kept]
