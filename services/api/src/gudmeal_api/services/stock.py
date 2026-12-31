"""Counting what a shop has (docs/adr/0043-shop-and-rider-records.md), for shops that want it: `MenuItem.stock_left`. An order
that reaches the shop takes its share, one that is called off gives it back, and with none left the item is sold out."""

from __future__ import annotations

from typing import Any

from ..domain.hours import availability
from ..domain.models import MenuItem, Order, Vertical
from ..domain.order_state import OrderStatus
from ..domain.pricing import wanted
from ..repositories import Repositories, Transaction
from .notices import Notifier

S = OrderStatus
OVER = {S.DRAFT, S.PENDING_PAYMENT, S.CANCELLED, S.REFUND_PENDING, S.REFUNDED}


class Stock:
    def __init__(self, repos: Repositories, notifier: Notifier) -> None:
        self.repos = repos
        self.notifier = notifier

    async def take(self, payload: dict[str, Any]) -> None:
        """An order is with the shop. Told twice, it takes its share once."""
        order_id = str(payload["order_id"])
        order = await self.repos.orders.get(order_id)
        if order is None or not order.lines or order.stock_taken is not None:
            return
        items = await self.repos.items.get_many(list(wanted(order.lines)))
        if all(item.stock_left is None for item in items.values()):
            return  # most shops don't count

        async def fn(tx: Transaction) -> tuple[list[str], list[str]]:
            order, counted = await self._read(tx, order_id)
            if order is None or order.stock_taken is not None or order.status in OVER:
                return [], []
            taken: dict[str, int] = {}
            gone, short = [], []
            for item_id, number in wanted(order.lines).items():
                item = counted.get(item_id)
                if item is None or item.stock_left is None:
                    continue
                taken[item_id] = min(number, item.stock_left)
                left = item.stock_left - taken[item_id]
                if taken[item_id] < number:  # two people paid for the last one
                    short.append(f"{number} {item.name}, but you counted {item.stock_left}")
                elif left == 0:
                    gone.append(item.name)
                tx.update(
                    self.repos.items.path(item_id),
                    {"stock_left": left, **({} if left else availability(False))},
                )
            tx.update(self.repos.orders.path(order_id), {"stock_taken": taken})
            return gone, short

        gone, short = await self.repos.store.run_transaction(fn)
        about = {"order_id": order_id, "restaurant_id": order.restaurant_id}
        if short:
            await self.notifier.notify_restaurant(
                order.restaurant_id,
                f"Check order {order.short_code}",
                f"It has {'; '.join(short)}.",
                about,
            )
        if gone:
            await self.notifier.notify_restaurant(
                order.restaurant_id,
                "Sold out",
                f"{', '.join(gone)}: the last one was just ordered. Tell us on your menu when you have more.",
                {**about, "about": "menu"},  # that is where the shops' website goes with it, not to the order
            )

    async def give_back(self, payload: dict[str, Any]) -> None:
        """An order was called off before anybody took the things away."""
        order_id = str(payload["order_id"])
        order = await self.repos.orders.get(order_id)
        if order is None or not order.stock_taken or not comes_back(order):
            return

        async def fn(tx: Transaction) -> None:
            order, counted = await self._read(tx, order_id)
            if order is None or not order.stock_taken:
                return
            for item_id, number in order.stock_taken.items():
                item = counted.get(item_id)
                if item is None or item.stock_left is None or not number:
                    continue
                tx.update(
                    self.repos.items.path(item_id),
                    {
                        "stock_left": item.stock_left + number,
                        **({} if item.stock_left else availability(True)),
                    },
                )
            tx.update(self.repos.orders.path(order_id), {"stock_taken": {}})

        await self.repos.store.run_transaction(fn)

    async def _read(self, tx: Transaction, order_id: str) -> tuple[Order | None, dict[str, MenuItem]]:
        doc = await tx.get(self.repos.orders.path(order_id))
        if doc is None:
            return None, {}
        order = self.repos.orders.parse(doc)
        found: dict[str, MenuItem] = {}
        for item_id in order.stock_taken or wanted(order.lines):
            if item := await tx.get(self.repos.items.path(item_id)):
                found[item_id] = self.repos.items.parse(item)
        return order, found


def comes_back(order: Order) -> bool:
    """Packed goods go back on the shelf until a rider has them. A dish that is cooked for somebody does not."""
    return order.picked_up_at is None and (order.ready_at is None or order.vertical != Vertical.FOOD)
