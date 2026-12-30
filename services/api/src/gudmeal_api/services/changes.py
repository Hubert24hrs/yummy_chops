"""A shop runs out of something after it took an order (docs/adr/0046-sold-out-after-the-order.md). It says so and can offer
something else, the customer decides, and what they don't get is paid back at once. The rules are in domain/changes.py."""

from __future__ import annotations

import logging
import math
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field

from ..domain.changes import (
    SOLD_OUT,
    Answer,
    By,
    decided,
    ends_the_order,
    find,
    next_step,
    owes,
    unit_price,
    without,
)
from ..domain.hours import availability
from ..domain.models import CartLine, OptionSelection, Order, OrderChange, OrderEvent, PricedLine
from ..domain.money import format_naira
from ..domain.notices import Notice, Way
from ..domain.order_rules import may_change_items, open_changes
from ..domain.order_state import ActorType, OrderStatus
from ..domain.pricing import price_line, too_few
from ..domain.wording import (
    change_news,
    change_news_for_shop,
    check_the_offer,
    for_a_friend,
    gone,
    please_choose,
    some,
)
from ..errors import (
    AlreadyDecided,
    Conflict,
    DearerReplacement,
    InvalidTransition,
    ItemUnavailable,
    NotFound,
    ValidationFailed,
)
from ..logging_setup import log_event
from ..repositories import Repositories, Transaction, to_doc
from ..security.rbac import Principal, require_restaurant
from .infra import Emitter, TaskQueue
from .limits import OperationsLimits
from .notices import Notifier
from .orders import OrderService, off
from .payments import PaymentService

logger = logging.getLogger(__name__)
S = OrderStatus
A = ActorType
TASK_CHANGE_ANSWER = "/internal/tasks/change-answer"
#: A refund that can't be made now (the customer's bank took the payment back) is tried again this much later.
TRY_AGAIN_AFTER = timedelta(hours=6)
#: So often a shop can say that something of one order is sold out. Then it is time to talk to each other.
MOST_CHANGES = 30


def utcnow() -> datetime:
    return datetime.now(UTC)


class InsteadInput(BaseModel):
    item_id: str = Field(min_length=1, max_length=80)
    selections: list[OptionSelection] = Field(default_factory=list, max_length=10)


class SoldOutInput(BaseModel):
    """Something of an order that the shop has not got after all."""

    #: Made by the page once per report: sent twice (a second tap, an answer that got lost), it counts once.
    id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{8,64}$")
    line: int = Field(ge=0, le=500)  # its place in the order
    item_id: str = Field(min_length=1, max_length=80)  # what the shop's page shows at that place
    quantity: int = Field(ge=1, le=50)  # how many of them are missing
    replacement: InsteadInput | None = None
    same_price: bool = False  # the replacement costs more, and the shop gives the difference
    note: str | None = Field(default=None, max_length=300)  # for the customer
    sold_out: bool = False  # nobody else can have it either: off the menu


class _NothingLeft(Exception):
    """Without it there is no order any more."""


class _SeenBefore(Exception):
    """The same report came twice at the same moment, and the other one was faster."""


class OrderChanges:
    def __init__(
        self,
        repos: Repositories,
        orders: OrderService,
        payments: PaymentService,
        *,
        limits: OperationsLimits,
        notifier: Notifier,
        tasks: TaskQueue,
        emitter: Emitter,
    ) -> None:
        self.repos = repos
        self.orders = orders
        self.payments = payments
        self.limits = limits
        self.notifier = notifier
        self.tasks = tasks
        self.emitter = emitter

    # ============================================================================ the shop
    async def report(self, principal: Principal, order_id: str, data: SoldOutInput) -> Order:
        """The shop has not got something. What happens now is what the customer chose at checkout: they are asked, or it
        comes off the order, or the order is called off."""
        order = await self.orders.get(order_id)
        actor, actor_id = self.orders.shop_actor(principal, order)
        if data.sold_out:
            require_restaurant(principal, order.restaurant_id, "menu", "menu_availability")
        if data.id and (known := find(order, data.id)) is not None:
            if data.sold_out:  # the first time may have ended before this
                await self.orders.off_the_menu([known.item_id])
            if known.state == "waiting":
                await self._ask_customer(order, known)
            else:
                await self._tell(order, known)
            return order
        line = _missing(order, data)
        offer, allergies = None, list[str]()
        if data.replacement and order.if_unavailable == "ask":  # else they don't want to be asked
            offer, allergies = await self._offer(order, line, data)
        on_menu = await self.repos.items.get(line.item_id) if data.sold_out else None
        now = utcnow()
        minutes = (await self.limits.get()).changes.answer_minutes
        change = OrderChange(
            id=data.id or uuid.uuid4().hex,
            line=data.line,
            item_id=line.item_id,
            name=line.name,
            options=line.selection_labels,
            quantity=data.quantity,
            member_uid=line.member_uid,
            replacement=offer,
            allergies=allergies,
            note=(data.note or "").strip() or None,
            taken_off=on_menu is not None and on_menu.is_available,
            had_left=on_menu.stock_left if on_menu else None,
            asked_at=now,
            asked_by=actor_id,
            answer_by=now + timedelta(minutes=minutes),
        )
        by: dict[str, Any] = {"actor_type": actor, "actor_id": actor_id}

        def still(o: Order) -> None:
            if find(o, change.id):
                raise _SeenBefore
            _missing(o, data)

        try:
            if order.if_unavailable == "cancel":
                order = await self._call_off(order, change, by="rule", check=still, **by)
            elif order.if_unavailable == "remove":
                change = change.model_copy(update={"answer_by": None})
                try:
                    order = await self._settle(order, change, "remove", by="rule", check=still, **by)
                except _NothingLeft:
                    order = await self._call_off(order, change, by="rule", check=still, **by)
            else:
                order = await self._ask(order, change, check=still, **by)
        except _SeenBefore:
            return await self.orders.get(order_id)
        if data.sold_out:
            await self.orders.off_the_menu([line.item_id])
        if actor == A.STAFF:
            await self.orders.for_the_shop(
                principal, order, "sold_out_for_shop", data.note, gone=gone(change), change_id=change.id
            )
        return order

    async def take_back(self, principal: Principal, order_id: str, change_id: str) -> Order:
        """The shop found it after all, and the customer has not decided yet. What the report took off the menu goes back."""
        order = await self.orders.get(order_id)
        actor, actor_id = self.orders.shop_actor(principal, order)
        change = _known(order, change_id)
        if (
            change.answered_by == "shop"
        ):  # pressed twice, or the first time ended before the menu had it again
            if change.taken_off:
                await self.orders.back_on_the_menu(change.item_id, change.had_left)
            return order

        def found(o: Order) -> dict[str, Any]:
            now_known = _waiting(o, change_id)
            done = now_known.model_copy(
                update={"state": "withdrawn", "answered_at": utcnow(), "answered_by": "shop"}
            )
            changes = [done if c.id == change_id else c for c in o.changes]
            return {"changes": changes, "change_due_at": next_step(changes), "updated_at": utcnow()}

        order, _ = await self.orders.record(
            order_id,
            found,
            note="sold_out_found",
            actor_type=actor,
            actor_id=actor_id,
            gone=gone(change),
            change_id=change_id,
        )
        if change.taken_off:
            await self.orders.back_on_the_menu(change.item_id, change.had_left)
        await self._tell(order, _known(order, change_id))
        if actor == A.STAFF:
            await self.orders.for_the_shop(
                principal, order, "found_for_shop", None, gone=gone(change), change_id=change_id
            )
        return order

    async def _offer(
        self, order: Order, line: PricedLine, data: SoldOutInput
    ) -> tuple[PricedLine, list[str]]:
        """What the shop offers instead, at the price the customer would pay, and what in it they are allergic to."""
        assert data.replacement is not None
        shop = await self.repos.restaurants.get(order.restaurant_id)
        item = await self.repos.items.get(data.replacement.item_id)
        if shop is None or item is None or item.restaurant_id != shop.menu_id or item.requires_prescription:
            raise ItemUnavailable("Choose something from your menu", details={"field": "replacement"})
        if item.id == line.item_id and data.sold_out:
            raise ValidationFailed(
                f"You offer {item.name} instead, so it can't be sold out", details={"field": "sold_out"}
            )
        # The same dish with another choice: the order has these already, also when they were the last ones.
        has = _held_by(order, item.id, data.quantity) if item.id == line.item_id else 0
        if item.stock_left is not None and has:
            item = item.model_copy(
                update={
                    "stock_left": item.stock_left + has,
                    "is_available": item.is_available or item.stock_left == 0,
                }
            )
        groups = await self.repos.option_groups.get_many(item.option_group_ids)
        wanted = CartLine(
            item_id=item.id,
            quantity=data.quantity,
            selections=data.replacement.selections,
            notes=line.notes,  # an allergy is still one
        )
        offer = price_line(wanted, item, groups)
        if (offer.item_id, offer.selections) == (line.item_id, line.selections):
            raise ValidationFailed("That is what is sold out", details={"field": "replacement"})
        if too_few([wanted], {item.id: item}):
            raise ItemUnavailable(
                f"You counted only {item.stock_left} of {item.name}", details={"left": item.stock_left}
            )
        dearer = offer.line_total_kobo - unit_price(line) * data.quantity
        if dearer > 0:
            if not data.same_price:
                raise DearerReplacement(
                    f"{some(data.quantity, item.name)} costs {format_naira(dearer)} more. Offer it for the same price, or "
                    "choose something else.",
                    details={"difference_kobo": dearer},
                )
            offer = offer.model_copy(
                update={
                    "unit_price_kobo": unit_price(line),
                    "options_unit_price_kobo": 0,
                    "line_total_kobo": unit_price(line) * data.quantity,
                }
            )
        eater = await self.repos.customers.get(line.member_uid or order.customer_id)
        warned = self.orders.quotes.allergies(eater, [item], order.vertical)
        return offer.model_copy(update={"member_uid": line.member_uid}), warned.get(item.id, [])

    # ============================================================================ the customer
    async def answer(self, principal: Principal, order_id: str, change_id: str, answer: Answer) -> Order:
        """What the customer wants: what is offered, or nothing instead, or not the order any more."""
        order = await self.orders.get(order_id)
        if order.customer_id != principal.uid:  # in a group order the host decides, as the order is theirs
            raise NotFound("Order not found")
        change = _known(order, change_id)
        if change.state != "waiting":
            if change.answered_by == "customer" and change.state == BECOMES[answer]:
                return order  # the answer to their first tap was lost
            raise _too_late(change)
        if answer == "accept" and change.replacement is None:
            raise ValidationFailed(
                f"{order.restaurant_name} offered nothing instead", details={"field": "answer"}
            )
        return await self._decide(
            order, change, answer, by="customer", actor_type=A.CUSTOMER, actor_id=principal.uid
        )

    async def time_is_up(self, payload: dict[str, Any]) -> None:
        """Task handler: nobody answered. It comes off the order; nothing is replaced without a yes."""
        order = await self.repos.orders.get(str(payload["order_id"]))
        change = find(order, str(payload["change_id"])) if order else None
        if order is None or change is None or change.state != "waiting":
            return
        if change.answer_by is not None and change.answer_by - utcnow() > timedelta(seconds=5):
            return
        try:
            await self._decide(
                order, change, "remove", by="nobody", actor_type=A.SYSTEM, actor_id="scheduler"
            )
        except Conflict:  # the customer, or the end of the order, was a moment faster
            logger.info("change decided already", extra={"extra_fields": {"order_id": order.id}})

    # ============================================================================ what follows from it
    async def _ask(
        self,
        order: Order,
        change: OrderChange,
        *,
        check: Callable[[Order], None],
        actor_type: ActorType,
        actor_id: str,
    ) -> Order:
        def ask(o: Order) -> dict[str, Any]:
            check(o)
            changes = [*o.changes, change]
            return {"changes": changes, "change_due_at": next_step(changes), "updated_at": change.asked_at}

        offer = change.replacement
        order, _ = await self.orders.record(
            order.id,
            ask,
            note="sold_out",
            actor_type=actor_type,
            actor_id=actor_id,
            gone=gone(change),
            instead=some(offer.quantity, offer.name) if offer else None,
            change_id=change.id,
        )
        await self._ask_customer(order, change)
        return order

    async def _ask_customer(self, order: Order, change: OrderChange) -> None:
        """Also when the shop reports it again: the first time may have ended before this. Nobody is asked twice."""
        assert change.answer_by is not None
        left = max(0, math.ceil((change.answer_by - utcnow()).total_seconds()))
        await self.tasks.enqueue(
            TASK_CHANGE_ANSWER, {"order_id": order.id, "change_id": change.id}, delay_seconds=left
        )
        await self.notifier.notify_user(
            order.customer_id,
            *please_choose(order, change),
            {"order_id": order.id, "status": order.status.value, "change_id": change.id},
            kind=Notice.ORDER,
            until=change.answer_by,
            once=f"{order.id}:sold-out:{change.id}",
            also=(Way.SMS,),
        )
        if change.member_uid and change.allergies and for_a_friend(order, change):
            await self.notifier.notify_user(
                change.member_uid,
                *check_the_offer(order, change),
                {"group_order_id": order.group_order_id or ""},
                kind=Notice.GROUP_ORDER,
                until=change.answer_by,
                once=f"{order.id}:sold-out:{change.id}:check",
            )

    async def _decide(
        self,
        order: Order,
        change: OrderChange,
        answer: Answer,
        *,
        by: By,
        actor_type: ActorType,
        actor_id: str,
    ) -> Order:
        who: dict[str, Any] = {"by": by, "actor_type": actor_type, "actor_id": actor_id}
        if answer != "cancel_order":
            try:
                order = await self._settle(order, change, answer, **who)
                await self._tell_shop(order, _known(order, change.id))
                return order
            except _NothingLeft:
                pass
        order = await self._call_off(order, change, **who)
        await self._tell_shop(order, _known(order, change.id))
        return order

    async def _settle(
        self,
        order: Order,
        change: OrderChange,
        answer: Answer,
        *,
        by: By,
        actor_type: ActorType,
        actor_id: str,
        check: Callable[[Order], None] | None = None,
    ) -> Order:
        """The order goes on without it, or with what the shop offered. `check`: it was not in the order's list before."""
        now = utcnow()
        paid_with = await self._paid_with(order, change)
        most = await self.payments.left_of(paid_with) if paid_with else None

        async def fn(tx: Transaction) -> Order:
            data = await tx.get(self.repos.orders.path(order.id))
            if data is None:
                raise NotFound("Order not found")
            o = Order.model_validate(data)
            if check:
                check(o)
            known = change if check else _waiting(o, change.id)
            left = without(o, known, replaced=answer == "accept", most=most)
            if left is None:
                raise _NothingLeft
            taken = await self._take(tx, o, known) if answer == "accept" else None
            updates = decided(o, known, left, replaced=answer == "accept", by=by, now=now, taken=taken)
            offer = known.replacement if answer == "accept" else None
            event = OrderEvent.note(
                o,
                "sold_out_replaced" if offer else "sold_out_removed",
                actor_type=actor_type,
                actor_id=actor_id,
                at=now,
                gone=gone(known),
                instead=some(offer.quantity, offer.name) if offer else None,
                by=by,
                refund_kobo=left.refund_kobo,
                change_id=known.id,
            )
            self.orders.write_transition(tx, o.id, updates, event)
            return Order.model_validate({**o.model_dump(), **updates})

        order = await self.repos.store.run_transaction(fn)
        done = _known(order, change.id)
        await self._tell(order, done)
        if owes(done):
            await self.emitter.emit("order.item_changed", {"order_id": order.id, "change_id": done.id})
        return order

    async def _take(self, tx: Transaction, order: Order, change: OrderChange) -> dict[str, int] | None:
        """What comes instead leaves the shop's count, when the shop counts it. The same dish with another choice does not:
        the order has it already. Returns what the order holds of it now."""
        offer = change.replacement
        doc = await tx.get(self.repos.items.path(offer.item_id)) if offer else None
        item = self.repos.items.parse(doc) if doc else None
        if offer is None or item is None or item.stock_left is None:
            return None
        has = _held_by(order, offer.item_id, change.quantity) if offer.item_id == change.item_id else 0
        more = max(0, offer.quantity - has)
        if item.stock_left < more:
            raise ItemUnavailable(
                f"{offer.name} is sold out now too. Please choose something else",
                details={"item_id": offer.item_id},
            )
        if more:
            left = item.stock_left - more
            tx.update(
                self.repos.items.path(offer.item_id),
                {"stock_left": left, **({} if left else availability(False))},
            )
        return {offer.item_id: offer.quantity}

    async def _call_off(
        self,
        order: Order,
        change: OrderChange,
        *,
        by: By,
        actor_type: ActorType,
        actor_id: str,
        check: Callable[[Order], None] | None = None,
    ) -> Order:
        """There is no order without it, or the customer does not want one."""
        reason = f"{gone(change)} is sold out"

        def still(o: Order) -> None:
            if check:
                check(o)
            else:
                _waiting(o, change.id)

        def ended(o: Order) -> dict[str, Any]:
            whose = off("customer", SOLD_OUT) if by == "customer" else off("restaurant", reason)
            return {**whose, **ends_the_order(o, find(o, change.id) or change, by=by, now=utcnow())}

        return await self.orders.transition(
            order.id,
            S.REFUND_PENDING,
            actor_type=actor_type,
            actor_id=actor_id,
            reason=reason,
            patch=ended,
            metadata=await self.orders.all_back(order, lambda _: "shop_cannot_fulfil"),
            check=still,
        )

    # ============================================================================ who hears of it
    async def _tell(self, order: Order, change: OrderChange) -> None:
        """The customer, when somebody or something else decided; in a group also whose it was."""
        data = {"order_id": order.id, "status": order.status.value, "change_id": change.id}
        news = change_news(order, change)
        if news and change.answered_by != "customer":
            await self.notifier.notify_user(
                order.customer_id,
                *news,
                data,
                kind=Notice.ORDER,
                once=f"{order.id}:sold-out:{change.id}:{change.state}",
            )
        friend = change.member_uid
        if friend is None or friend == order.customer_id or order.group_order_id is None:
            return
        if change.state == "accepted" and change.replacement is not None:
            title, text = (
                f"{change.replacement.name} instead of {change.name}",
                f"{order.restaurant_name} had no {change.name}. {order.customer_name or 'Your host'} chose "
                f"{some(change.replacement.quantity, change.replacement.name)} for you",
            )
        elif change.state == "removed":
            title, text = (
                f"{change.name} is off the group order",
                f"It was sold out at {order.restaurant_name}. Whoever paid for it gets {format_naira(change.refund_kobo)} "
                "back",
            )
        else:
            return
        await self.notifier.notify_user(
            friend,
            title,
            text,
            {"group_order_id": order.group_order_id},
            kind=Notice.GROUP_ORDER,
            once=f"{order.id}:sold-out:{change.id}:{change.state}",
        )

    async def _tell_shop(self, order: Order, change: OrderChange) -> None:
        if news := change_news_for_shop(order, change):
            await self.notifier.notify_restaurant(
                order.restaurant_id,
                *news,
                {"order_id": order.id},
                once=f"{order.id}:sold-out:{change.id}:{change.state}",
            )

    # ============================================================================ the money
    async def pay_back(self, payload: dict[str, Any]) -> None:
        """What the order costs less goes back to whoever paid it. Asked twice, it goes back once."""
        order = await self.repos.orders.get(str(payload["order_id"]))
        for change in order.changes if order else ():
            if order is not None and owes(change):
                await self._pay_back(order, change)

    async def _pay_back(self, order: Order, change: OrderChange) -> None:
        paid_with = await self._paid_with(order, change)
        try:
            refund_id = await self.payments.refund_sold_out(
                order, change, paid_with=paid_with, reason=f"{gone(change)} was sold out"
            )
        except ValidationFailed as exc:
            log_event(
                logger,
                "refund for something sold out not possible",
                logging.ERROR,
                order_id=order.id,
                change_id=change.id,
                problem=exc.message,
            )
            answers = [c.answer_by for c in open_changes(order) if c.answer_by is not None]
            due = min([*answers, utcnow() + TRY_AGAIN_AFTER])  # another question may wait next to it
            await self.repos.orders.update(order.id, {"change_due_at": due})
            return

        async def fn(tx: Transaction) -> None:
            data = await tx.get(self.repos.orders.path(order.id))
            if data is None:
                return
            changes = [
                c.model_copy(update={"refund_id": refund_id}) if c.id == change.id else c
                for c in Order.model_validate(data).changes
            ]
            tx.update(
                self.repos.orders.path(order.id),
                to_doc({"changes": changes, "change_due_at": next_step(changes)}),
            )

        await self.repos.store.run_transaction(fn)

    async def _paid_with(self, order: Order, change: OrderChange) -> str | None:
        """The payment that covered the friend whose it was, when everybody of a group paid their own share."""
        if change.member_uid is None or order.group_order_id is None:
            return None
        group = await self.repos.group_orders.get(order.group_order_id)
        share = group.share(change.member_uid) if group else None
        return share.payment_reference if share else None

    async def repair(self, older_than: timedelta = timedelta(minutes=2)) -> dict[str, int]:
        """The sweep: questions whose timer got lost, and refunds that were never made. Safe to repeat."""
        cutoff = utcnow() - older_than
        done = 0
        for order in await self.repos.orders.find(
            where=[("change_due_at", "<", cutoff)], order_by=[("change_due_at", "asc")], limit=200
        ):
            try:
                for change in open_changes(order):
                    if change.answer_by is not None and change.answer_by < cutoff:
                        await self.time_is_up({"order_id": order.id, "change_id": change.id})
                await self.pay_back({"order_id": order.id})
                await self._mark(order.id)
                done += 1
            except Exception:  # one odd order must not keep the others waiting
                logger.exception("change not finished", extra={"extra_fields": {"order_id": order.id}})
        return {"changes_finished": done}

    async def _mark(self, order_id: str) -> None:
        """Nothing is left to do for an order, and it still says so: the next sweep need not look at it."""

        async def fn(tx: Transaction) -> None:
            data = await tx.get(self.repos.orders.path(order_id))
            order = Order.model_validate(data) if data else None
            if order is not None and order.change_due_at and next_step(order.changes) is None:
                tx.update(self.repos.orders.path(order_id), {"change_due_at": None})

        await self.repos.store.run_transaction(fn)


#: What each answer makes of it.
BECOMES = {"accept": "accepted", "remove": "removed", "cancel_order": "order_cancelled"}


def _missing(order: Order, data: SoldOutInput) -> PricedLine:
    """The line that the shop has not got, when it can still say so."""
    if not may_change_items(order):
        raise InvalidTransition(
            "Accept the order first"
            if order.status == S.SUBMITTED_TO_RESTAURANT
            else "This order is not being prepared any more"
        )
    line = order.lines[data.line] if data.line < len(order.lines) else None
    if line is None or line.item_id != data.item_id or data.quantity > line.quantity:
        raise Conflict("This order has changed. Please look at it again", details={"field": "line"})
    if any(c.line == data.line for c in open_changes(order)):
        raise Conflict(f"The customer is choosing already what to do about {line.name}")
    if len(order.changes) >= MOST_CHANGES:
        raise Conflict("Too much has changed in this order. Please contact support")
    return line


def _held_by(order: Order, item_id: str, quantity: int) -> int:
    """How many of these the order took from the shop's count."""
    return min(quantity, (order.stock_taken or {}).get(item_id, 0))


def _known(order: Order, change_id: str) -> OrderChange:
    change = find(order, change_id)
    if change is None:
        raise NotFound("We can't find this question")
    return change


def _waiting(order: Order, change_id: str) -> OrderChange:
    change = _known(order, change_id)
    if change.state != "waiting":
        raise _too_late(change)
    return change


def _too_late(change: OrderChange) -> AlreadyDecided:
    return AlreadyDecided(
        f"This is decided already: {change.name} "
        + {
            "accepted": "is replaced",
            "removed": "is off the order",
            "order_cancelled": "was sold out, and the order is cancelled",
        }.get(change.state, "is there after all" if change.answered_by == "shop" else "was sold out"),
        details={"state": change.state},
    )


__all__ = ["TASK_CHANGE_ANSWER", "InsteadInput", "OrderChanges", "SoldOutInput"]
