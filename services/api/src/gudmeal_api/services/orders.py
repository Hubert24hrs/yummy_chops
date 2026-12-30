"""Order lifecycle orchestration. All status changes go through `transition()` (Firestore transaction). Who may do what,
when it is late and what people are told: domain/order_rules.py, domain/times.py and domain/wording.py."""

from __future__ import annotations

import logging
import math
import secrets
import time
import uuid
from collections.abc import AsyncIterator, Callable, Collection, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..domain.changes import called_off_while_asking
from ..domain.geo import haversine_km
from ..domain.hours import availability
from ..domain.models import (
    AssignmentStatus,
    DeliveryAddress,
    Fulfillment,
    IfUnavailable,
    Order,
    OrderEvent,
    PaymentSummary,
    Vertical,
    Voucher,
)
from ..domain.money import format_naira
from ..domain.notices import Notice, Way
from ..domain.order_rules import (
    AT_THE_SHOP,
    MOVING,
    NOT_PAID,
    WITH_THE_SENDER,
    customer_may_cancel,
    dispute_deadline,
    may_edit_instructions,
    needs_ready,
    no_refund_now,
    open_changes,
    shop_actions,
    staff_moves,
    waited_too_long,
)
from ..domain.order_state import ACTIVE_FULFILMENT, SO_FAR, ActorType, OrderStatus, assert_transition
from ..domain.people import dialled, first_profile, order_code, waybill_code
from ..domain.refunds import (
    SMALLER_ORDER,
    Liability,
    ReasonCode,
    RefundConfig,
    RefundLine,
    RefundPlan,
    Taken,
    by_hand,
    left_of,
    propose,
    reasons_for,
    stage_of,
)
from ..domain.times import COOKING, PARCEL_DISPATCH_LEAD, ready_by
from ..domain.watch import TASK_WATCH_ORDER
from ..domain.wording import (
    called_off,
    cancelled_by,
    clock,
    news_for_customer,
    news_for_shop,
    rider_at_sender,
    rider_at_shop,
    rider_outside,
)
from ..errors import (
    CodeNeeded,
    Conflict,
    IncorrectCode,
    InvalidTransition,
    NotFound,
    NotReady,
    NotYourDelivery,
    OrderStopped,
    PermissionDenied,
    PriceChanged,
    QuoteExpired,
    ValidationFailed,
    VoucherInvalid,
)
from ..ledger.audit import AuditLog
from ..maps import RouteEstimate
from ..repositories import Repositories, Transaction, TypedCollection, to_doc
from ..security.compare import same_code
from ..security.rbac import Permission, Principal, require, require_restaurant
from .arrivals import Arrivals
from .blocks import Blocks
from .infra import Emitter, TaskQueue
from .limits import OperationsLimits
from .notices import Notifier
from .quotes import QuoteService, quoted_route, starts_on

logger = logging.getLogger(__name__)
S = OrderStatus
A = ActorType
_SHORT_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"

TASK_RESTAURANT_TIMEOUT = "/internal/tasks/restaurant-accept-timeout"
TASK_UNPAID_EXPIRY = "/internal/tasks/unpaid-order-expiry"
TASK_PARCEL_RELEASE = "/internal/tasks/parcel-release"
TASK_SCHEDULED_RELEASE = "/internal/tasks/scheduled-order-release"
PARCEL_MERCHANT_ID = "gm-send"  # pseudo-merchant id for courier jobs (no partner owns it)
#: Orders of a cart delivered to addresses this close together are one trip to one door (ADR-0031).
SAME_DOOR_KM = 0.1
MAX_ORDERS_PER_CHECKOUT = 10  # a mixed cart: one order per shop, paid at once (ADR-0030)
REPAIR_WINDOW = timedelta(days=3)  # how far back the sweep looks for money paid on cancelled orders
#: The payment company is asked about an unpaid order this long; then it ends without an answer.
ASK_ABOUT_PAYMENT_FOR = timedelta(days=1)
#: Seconds for one round of the sweep through them: the company may not answer, and other steps wait for theirs.
UNPAID_ROUND = 45.0
ASK_CUSTOMER = "Ask the customer to read it out again"  # after a wrong code
ASK_RECIPIENT = "Ask the person who receives it to read it out again"
TO_THE_HUB = "This delivery was stopped. Please bring the package to the hub"
#: A rider's tap that could not be sent at once counts from when it was made, but not from longer ago than this.
TAPS_COUNT_FOR = timedelta(minutes=30)
#: What a rider says they did with an order.
Claim = Literal["collected", "delivered"]


def utcnow() -> datetime:
    return datetime.now(UTC)


def short_code() -> str:
    return "".join(secrets.choice(_SHORT_ALPHABET) for _ in range(6))


async def unused_code(where: TypedCollection[Any], field: str, start: str = "") -> str:
    """A code by which somebody finds an order or a request on the phone: nothing else has it."""
    code = start + short_code()
    while await where.find(where=[(field, "==", code)], limit=1):
        code = start + short_code()
    return code


def new_code() -> str:
    return f"{secrets.randbelow(10_000):04d}"


Patch = dict[str, Any] | Callable[[Order], dict[str, Any]]
#: What an event says besides the new status; it can depend on the order as it is when it changes.
Facts = dict[str, Any] | Callable[[Order], dict[str, Any]]


class Confirmation(BaseModel):
    """How somebody of the team knows that an order arrived."""

    kind: Literal["code", "called_customer", "customer_message", "photo"]
    code: str | None = Field(default=None, max_length=12)
    note: str | None = Field(default=None, max_length=500)


class OrderService:
    def __init__(
        self,
        repos: Repositories,
        quotes: QuoteService,
        *,
        emitter: Emitter,
        notifier: Notifier,
        tasks: TaskQueue,
        payments: Any,
        limits: OperationsLimits,
        arrivals: Arrivals,
        audit: AuditLog,
        blocks: Blocks,
        unpaid_order_ttl_seconds: int = 1800,
        code_max_attempts: int = 5,
    ) -> None:
        self.repos = repos
        self.blocks = blocks
        self.quotes = quotes
        self.emitter = emitter
        self.notifier = notifier
        self.tasks = tasks
        self.payments = payments
        self.limits = limits
        self.arrivals = arrivals
        self.audit = audit
        self.unpaid_ttl = unpaid_order_ttl_seconds
        self.code_max_attempts = code_max_attempts

    # ============================================================================ core transition
    @staticmethod
    def build_transition(
        order: Order,
        to: OrderStatus,
        *,
        actor_type: ActorType,
        actor_id: str,
        reason: str | None = None,
        patch: Patch | None = None,
        metadata: Facts | None = None,
        now: datetime,
    ) -> tuple[dict[str, Any], OrderEvent]:
        assert_transition(order.status, to, actor_type, reason)
        updates: dict[str, Any] = {"status": to, "updated_at": now, "version": order.version + 1}
        if patch:
            updates.update(patch(order) if callable(patch) else patch)
        if updates.get("cancelled_at") is not None:
            updates["cancelled_at"] = now  # exactly this step: that is how the texts know what called it off
        if to in (S.REFUND_PENDING, S.CANCELLED) and "changes" not in updates and open_changes(order):
            # It is over: nobody has to answer any more.
            updates |= called_off_while_asking(order, now, updates.get("stock_taken", order.stock_taken))
        _money_guard(order, to)
        _flow_guard(order, to, actor_type)
        _change_guard(order, to, actor_type)
        event = OrderEvent(
            id=uuid.uuid4().hex,
            order_id=order.id,
            from_status=order.status,
            to_status=to,
            actor_type=actor_type,
            actor_id=actor_id,
            reason=reason,
            at=now,
            metadata=metadata(order) if callable(metadata) else metadata or {},
        )
        return updates, event

    @staticmethod
    def write_transition(tx: Transaction, order_id: str, updates: dict[str, Any], event: OrderEvent) -> None:
        if updates:  # a line of the history may change nothing else
            tx.update(f"orders/{order_id}", to_doc(updates))
        tx.create(f"order_events/{event.id}", to_doc(event))

    async def transition(
        self,
        order_id: str,
        to: OrderStatus,
        *,
        actor_type: ActorType,
        actor_id: str,
        reason: str | None = None,
        patch: Patch | None = None,
        metadata: Facts | None = None,
        check: Callable[[Order], None] | None = None,
    ) -> Order:
        """Move an order on. `patch`: the fields that change with it; `check`: a last look at the order as it is now."""
        now = utcnow()
        captured: dict[str, Any] = {}

        async def fn(tx: Transaction) -> Order:
            data = await tx.get(f"orders/{order_id}")
            if data is None:
                raise NotFound("Order not found")
            order = Order.model_validate(data)
            if check:
                check(order)
            updates, event = self.build_transition(
                order,
                to,
                actor_type=actor_type,
                actor_id=actor_id,
                reason=reason,
                patch=patch,
                metadata=metadata,
                now=now,
            )
            if _frees_voucher(order, to, event):
                await self._release_voucher(tx, order)  # reads first: a transaction reads before it writes
            self.write_transition(tx, order_id, updates, event)
            captured["from"] = order.status
            captured["event"] = event
            return Order.model_validate({**order.model_dump(), **updates})

        updated = await self.repos.store.run_transaction(fn)
        await self.after_transition(updated, captured["from"], captured["event"])
        return updated

    async def after_transition(
        self, order: Order, previous: OrderStatus, event: OrderEvent, *, tell_customer: bool = True
    ) -> None:
        try:  # its news first: what follows from this step can have news of its own ("Your refund takes longer")
            await self._tell_about(order, previous, event, tell_customer=tell_customer)
        finally:
            await self.emitter.emit(f"order.{order.status.value}", _event_payload(order, previous, event))

    async def _tell_about(
        self, order: Order, previous: OrderStatus, event: OrderEvent, *, tell_customer: bool
    ) -> None:
        """Everybody hears of a step a single time, also when this runs twice."""
        if order.is_leg:
            return  # internal rider job of a waybill: the waybill sends the customer its own updates
        if stop := news_for_shop(order, previous):
            await self.notifier.notify_restaurant(
                order.restaurant_id, *stop, {"order_id": order.id}, once=f"{event.id}:shop"
            )
        if tell_customer and (news := news_for_customer(order, event)):
            # That the money arrived is one piece of news, although an order for later goes to the shop hours after it.
            paid = order.status in (S.PAID, S.SUBMITTED_TO_RESTAURANT)
            await self.notifier.notify_user(
                order.customer_id,
                *news,
                {"order_id": order.id, "status": order.status.value},
                kind=Notice.ORDER,
                once=f"{order.id}:paid" if paid else event.id,
                also=_worth_more(order),
            )

    async def on_called_off(self, payload: dict[str, Any]) -> None:
        """An order is called off, or its money goes back. The server may have stopped before anybody was told of it."""
        order = await self.repos.orders.get(str(payload["order_id"]))
        event = await self.repos.order_events.get(str(payload.get("event_id")))
        if order is not None and event is not None and order.status == event.to_status:
            await self._tell_about(order, event.from_status or order.status, event, tell_customer=True)

    async def record(
        self,
        order_id: str,
        change: Callable[[Order], dict[str, Any] | None],
        *,
        note: str,
        actor_type: ActorType,
        actor_id: str,
        **facts: Any,
    ) -> tuple[Order, bool]:
        """Something happens to an order without a new status: it is saved together with a line in the order's history.
        `change` gives the fields to save, or None when it happened already. Returns the order, and whether it is news."""
        now = utcnow()

        async def fn(tx: Transaction) -> tuple[Order, bool]:
            data = await tx.get(f"orders/{order_id}")
            if data is None:
                raise NotFound("Order not found")
            order = Order.model_validate(data)
            updates = change(order)
            if updates is None:
                return order, False
            line = OrderEvent.note(order, note, actor_type=actor_type, actor_id=actor_id, at=now, **facts)
            self.write_transition(tx, order_id, updates, line)
            return Order.model_validate({**order.model_dump(), **updates}), True

        return await self.repos.store.run_transaction(fn)

    # ============================================================================ reads
    async def get(self, order_id: str) -> Order:
        order = await self.repos.orders.get(order_id)
        if order is None:
            raise NotFound("Order not found")
        return order

    def assert_can_view(self, principal: Principal, order: Order) -> None:
        if order.customer_id == principal.uid:
            return
        if principal.can_on_restaurant(order.restaurant_id, "orders"):
            return
        if order.rider_id and order.rider_id == principal.uid:
            return
        if principal.can(Permission.ORDERS_READ_ALL):
            return
        raise NotFound("Order not found")  # do not reveal existence

    async def get_for(self, principal: Principal, order_id: str) -> Order:
        order = await self.get(order_id)
        self.assert_can_view(principal, order)
        return order

    async def all_of_customer(self, uid: str) -> list[Order]:
        orders = await self.repos.orders.find(where=[("customer_id", "==", uid)])
        return sorted((o for o in orders if not o.is_leg), key=lambda o: o.created_at, reverse=True)

    async def list_for_customer(self, uid: str, limit: int = 20) -> list[Order]:
        orders = await self.repos.orders.find(
            where=[("customer_id", "==", uid)], order_by=[("created_at", "desc")], limit=min(limit, 100)
        )
        return [o for o in orders if not o.is_leg]  # waybill rider jobs are internal

    async def list_for_restaurant(
        self,
        principal: Principal,
        restaurant_id: str,
        statuses: list[OrderStatus] | None = None,
        limit: int = 50,
    ) -> list[Order]:
        require_restaurant(principal, restaurant_id, "orders")
        where: list[Any] = [("restaurant_id", "==", restaurant_id)]
        if statuses:
            where.append(("status", "in", [s.value for s in statuses][:10]))
        return await self.repos.orders.find(
            where=where, order_by=[("created_at", "desc")], limit=min(limit, 200)
        )

    async def list_for_rider(
        self, uid: str, statuses: list[OrderStatus] | None = None, limit: int = 30
    ) -> list[Order]:
        where: list[Any] = [("rider_id", "==", uid)]
        if statuses:
            where.append(("status", "in", [s.value for s in statuses][:10]))
        return await self.repos.orders.find(
            where=where, order_by=[("created_at", "desc")], limit=min(limit, 100)
        )

    async def list_all(
        self,
        principal: Principal,
        status: OrderStatus | None = None,
        limit: int = 100,
        *,
        code: str | None = None,
        before: datetime | None = None,
    ) -> list[Order]:
        """The newest first; `before` turns the page. `code`: what somebody reads out on the phone, whatever the order's
        status: its code, a tracking number, or its id."""
        require(principal, Permission.ORDERS_READ_ALL)
        if asked := (code or "").strip():
            for field, value in (
                ("short_code", order_code(asked)),
                ("waybill.tracking_code", waybill_code(asked)),
                ("id", asked),
            ):
                found = await self.repos.orders.find(where=[(field, "==", value)], limit=20) if value else []
                if found:
                    return sorted(found, key=lambda o: o.created_at, reverse=True)
            return []
        where: list[Any] = [("status", "==", status.value)] if status else []
        if before is not None:
            where.append(("created_at", "<", before))
        return await self.repos.orders.find(
            where=where, order_by=[("created_at", "desc")], limit=min(limit, 500)
        )

    async def events(self, principal: Principal, order_id: str) -> list[OrderEvent]:
        await self.get_for(principal, order_id)
        return await self.repos.order_events.find(
            where=[("order_id", "==", order_id)], order_by=[("at", "asc")]
        )

    async def customer_codes(self, principal: Principal, order_id: str) -> dict[str, Any]:
        order = await self.get(order_id)
        if order.customer_id != principal.uid:
            raise NotFound("Order not found")
        codes = await self.repos.store.get(self.repos.codes_path(order_id)) or {}
        return {"delivery_code": codes.get("delivery_code"), "pickup_code": codes.get("pickup_code")}

    async def pickup_codes(self, orders: Iterable[Order]) -> dict[str, str]:
        """What the shop reads to a rider before it gives them an order, when the team has switched that on."""
        waiting = [
            o.id
            for o in orders
            if o.fulfillment == Fulfillment.DELIVERY and needs_ready(o) and o.status in AT_THE_SHOP
        ]
        if not waiting or not (await self.limits.get()).riders.pickup_code:
            return {}
        docs = await self.repos.store.get_many([self.repos.codes_path(i) for i in waiting])
        return {
            i: str(doc["pickup_code"])
            for i, doc in zip(waiting, docs, strict=True)
            if doc and doc.get("pickup_code")
        }

    # ============================================================================ customer flows
    async def create_from_quote(
        self,
        principal: Principal,
        quote_id: str,
        *,
        channel: Literal["app", "web", "ai_agent", "whatsapp", "admin"] = "app",
        contact_phone: str | None = None,
        group_order_id: str | None = None,
        members: Sequence[str] = (),
    ) -> Order:
        """`members`: whose each line is, in a group order."""
        quote = await self.quotes.get_quote(principal, quote_id)
        if quote.order_id:
            return await self.get(quote.order_id)  # creating twice from one quote is idempotent
        address = quote.delivery_address
        phone = (
            contact_phone or (address.contact_phone if address else None) or principal.phone or ""
        ).strip()
        if not phone and quote.fulfillment == Fulfillment.PICKUP:
            # The apps before this one ask no number of a group that collects its order. (For a delivery they have to give one:
            # the rider can't call whoever lives at another address.)
            saved = await self.repos.list_addresses(principal.uid)
            phone = next((a.contact_phone for a in saved if a.contact_phone), "")
        await self.blocks.ensure_may_order(
            principal.uid, phones=[principal.phone, phone], emails=[principal.email]
        )
        now = utcnow()
        if quote.expires_at < now:
            raise QuoteExpired("Your price quote expired; please review your cart again")

        # Re-validate against live data: availability, opening hours and unchanged prices.
        from ..domain.models import CartLine, QuoteRequest

        req = QuoteRequest(
            restaurant_id=quote.restaurant_id,
            lines=[
                CartLine(item_id=ln.item_id, quantity=ln.quantity, selections=ln.selections, notes=ln.notes)
                for ln in quote.lines
            ],
            fulfillment=quote.fulfillment,
            delivery_address=quote.delivery_address,
            scheduled_for=quote.scheduled_for,
            voucher_code=quote.breakdown.voucher_code,
        )
        # Reuse the quote's road distance: re-measuring could shift a fee with traffic, not with any change
        # the customer made.
        restaurant, result, _, _, eta, target, _ = await self.quotes.price_request(
            req,
            customer_id=principal.uid,
            numbers=[phone, principal.phone],
            placing=True,
            now=now,
            route=quoted_route(quote),
        )
        release_at = None
        if quote.scheduled_for is not None:
            release_at = starts_on(restaurant, target, timedelta(minutes=eta), now)
        if result.breakdown.total_kobo != quote.breakdown.total_kobo:
            raise PriceChanged(
                "Prices changed since your quote; please review your cart",
                details={
                    "quoted_total_kobo": quote.breakdown.total_kobo,
                    "new_total_kobo": result.breakdown.total_kobo,
                },
            )

        order_id = uuid.uuid4().hex
        if (
            quote.fulfillment == Fulfillment.DELIVERY
            and len("".join(ch for ch in phone if ch.isdigit())) < 10
        ):
            # The rider calls the customer at the door (guests have no phone on their account): owner, 2026-11-26.
            raise ValidationFailed(
                "Add a phone number so the rider can reach you", details={"field": "contact_phone"}
            )
        if address and contact_phone:
            address = address.model_copy(update={"contact_phone": contact_phone})
        order = Order(
            id=order_id,
            short_code=await unused_code(self.repos.orders, "short_code"),
            customer_id=principal.uid,
            customer_name=principal.name,
            customer_phone=dialled(contact_phone or principal.phone or phone) or None,
            vertical=restaurant.vertical,
            restaurant_id=restaurant.id,
            restaurant_name=restaurant.name,
            restaurant_location=restaurant.location,
            restaurant_address=restaurant.address,
            status=S.DRAFT,
            fulfillment=quote.fulfillment,
            lines=[
                line.model_copy(update={"member_uid": uid})
                for line, uid in zip(quote.lines, members or [None] * len(quote.lines), strict=True)
            ],
            if_unavailable=quote.if_unavailable,
            breakdown=quote.breakdown,
            settlement=quote.settlement,
            delivery_address=address,
            distance_km=quote.distance_km,
            scheduled_for=quote.scheduled_for,
            release_at=release_at,
            quote_id=quote.id,
            travel_minutes=quote.travel_minutes,
            estimated_delivery_at=quote.estimated_delivery_at,
            channel=channel,
            group_order_id=group_order_id,
            created_at=now,
            updated_at=now,
        )
        event = OrderEvent(
            id=uuid.uuid4().hex,
            order_id=order_id,
            from_status=None,
            to_status=S.DRAFT,
            actor_type=A.CUSTOMER,
            actor_id=principal.uid,
            at=now,
            metadata={"channel": channel},
        )

        async def fn(tx: Transaction) -> str:
            qdata = await tx.get(f"quotes/{quote.id}")
            if qdata and qdata.get("order_id"):
                return str(qdata["order_id"])
            await self._reserve_voucher(tx, order)  # may refuse; reads first, then its writes with the rest
            tx.update(f"quotes/{quote.id}", {"order_id": order_id})
            tx.create(f"orders/{order_id}", to_doc(order))
            tx.create(f"order_events/{event.id}", to_doc(event))
            return order_id

        created_id = await self.repos.store.run_transaction(fn)
        if created_id != order_id:
            return await self.get(created_id)
        await self.tasks.enqueue(TASK_UNPAID_EXPIRY, {"order_id": order_id}, delay_seconds=self.unpaid_ttl)
        await self._remember(principal, order.if_unavailable)
        return order

    async def _remember(self, principal: Principal, choice: IfUnavailable) -> None:
        """What they want when something is sold out: they find it chosen the next time, wherever they order."""
        profile = await self.repos.customers.get(principal.uid)
        if profile is None and choice != "ask":
            p = principal
            doc = first_profile(p.uid, p.name, p.phone, p.email, utcnow(), if_unavailable=choice)
            try:
                await self.repos.store.create(self.repos.customers.path(p.uid), to_doc(doc))
            except Conflict:  # another page of theirs made it just now
                await self.repos.customers.update(p.uid, {"if_unavailable": choice})
        elif profile is not None and profile.if_unavailable != choice:
            await self.repos.customers.update(principal.uid, {"if_unavailable": choice})

    async def checkout(
        self, principal: Principal, order_id: str, *, provider: str | None, idempotency_key: str
    ) -> dict[str, Any]:
        """Pay for an order on the payment gateway's page: card, bank transfer or USSD."""
        self.payments.gateways(provider)  # one we do not have is refused before the order changes
        order = await self.get(order_id)
        if order.customer_id != principal.uid:
            raise NotFound("Order not found")
        if order.is_leg:
            raise InvalidTransition("This is part of a waybill and is paid with the waybill")
        if order.group_order_id:
            group = await self.repos.group_orders.get(order.group_order_id)
            if group is not None and group.split_mode == "each":
                raise InvalidTransition("Everyone pays their own share from the group order")
        if order.status not in (S.DRAFT, S.PENDING_PAYMENT):
            raise InvalidTransition(f"This order is already {SO_FAR[order.status]}")
        if not (order.is_parcel or order.is_waybill):
            await self.quotes.check_still_there(order)
        if order.status == S.DRAFT:
            order = await self.transition(
                order_id, S.PENDING_PAYMENT, actor_type=A.CUSTOMER, actor_id=principal.uid
            )
        payment = await self.payments.initiate(order, principal, provider, idempotency_key)
        summary = PaymentSummary(
            provider=payment["provider"], reference=payment["reference"], status="pending"
        )

        async def fn(tx: Transaction) -> None:
            # Only while the order still waits for payment: the payer may have paid in the meantime (a checkout
            # link opened earlier), and "pending" must never be written over "paid".
            doc = await tx.get(f"orders/{order_id}")
            if doc is not None and doc.get("status") in (S.DRAFT.value, S.PENDING_PAYMENT.value):
                tx.update(f"orders/{order_id}", {"payment": to_doc(summary), "updated_at": utcnow()})

        await self.repos.store.run_transaction(fn)
        return {"order_id": order_id, "status": S.PENDING_PAYMENT.value, **payment}

    async def checkout_many(
        self, principal: Principal, order_ids: list[str], *, provider: str | None, idempotency_key: str
    ) -> dict[str, Any]:
        """Pay for a mixed cart: several orders of this customer, one per shop, with ONE payment (ADR-0030): one
        gateway checkout for the sum. When it is verified every order gets its share and goes to its shop, and is then
        prepared, dispatched, delivered, refunded and settled on its own."""
        self.payments.gateways(provider)  # one we do not have is refused before any order changes
        ids = list(dict.fromkeys(order_ids))
        if not ids or len(ids) > MAX_ORDERS_PER_CHECKOUT:
            raise ValidationFailed(f"Pay for 1 to {MAX_ORDERS_PER_CHECKOUT} orders at once")
        if len(ids) > 1:
            await self._join_trip(principal, ids)
        orders = [await self.get(oid) for oid in ids]
        if len(ids) > 1:
            for order in orders:
                if order.customer_id != principal.uid:
                    raise NotFound("Order not found")
                if order.is_leg or order.is_waybill or order.is_parcel or order.group_order_id:
                    raise InvalidTransition(f"Order {order.short_code} is paid on its own")
                if order.status not in (S.DRAFT, S.PENDING_PAYMENT):
                    raise InvalidTransition(f"Order {order.short_code} is already {SO_FAR[order.status]}")
        if len(ids) == 1:
            placed = await self.checkout(
                principal, ids[0], provider=provider, idempotency_key=f"{idempotency_key}:{ids[0]}"
            )
            return {
                **placed,
                "order_ids": ids,
                "orders": [{k: placed[k] for k in ("order_id", "status", "amount_kobo")}],
            }
        for order in orders:
            await self.quotes.check_still_there(order)
        orders = [
            await self.transition(o.id, S.PENDING_PAYMENT, actor_type=A.CUSTOMER, actor_id=principal.uid)
            if o.status == S.DRAFT
            else o
            for o in orders
        ]
        payment = await self.payments.initiate_basket(orders, principal, provider, idempotency_key)
        summary = to_doc(
            PaymentSummary(provider=payment["provider"], reference=payment["reference"], status="pending")
        )
        for oid in ids:

            async def fn(tx: Transaction, oid: str = oid) -> None:
                # As for one order: "pending" is never written over "paid".
                doc = await tx.get(f"orders/{oid}")
                if doc is not None and doc.get("status") in (S.DRAFT.value, S.PENDING_PAYMENT.value):
                    tx.update(f"orders/{oid}", {"payment": summary, "updated_at": utcnow()})

            await self.repos.store.run_transaction(fn)
        now = [await self.get(oid) for oid in ids]
        return {
            **payment,
            "order_id": ids[0],
            "order_ids": ids,
            "status": now[0].status.value,
            "orders": [
                {"order_id": o.id, "status": o.status.value, "amount_kobo": o.breakdown.total_kobo}
                for o in now
            ],
        }

    async def _join_trip(self, principal: Principal, ids: list[str]) -> None:
        """Orders paid together go to the same door: they become one trip for one rider (ADR-0031). Only the
        customer's own orders still waiting for payment; one that is already in a trip keeps it."""
        orders = [await self.get(oid) for oid in ids]
        if any(o.customer_id != principal.uid for o in orders):
            raise NotFound("Order not found")
        waiting = [
            o
            for o in orders
            if o.status in (S.DRAFT, S.PENDING_PAYMENT)
            and o.fulfillment == Fulfillment.DELIVERY
            and not (o.is_leg or o.is_waybill or o.is_parcel or o.group_order_id)
        ]
        # Only orders going to the same door: the rider takes the whole trip to the first order's address.
        door = next((o.delivery_address.location for o in waiting if o.delivery_address), None)
        waiting = [
            o
            for o in waiting
            if door is not None
            and o.delivery_address is not None
            and haversine_km(o.delivery_address.location, door) <= SAME_DOOR_KM
        ]
        if len(waiting) < 2:
            return
        trip_id = next((o.trip_id for o in waiting if o.trip_id), None) or f"T-{uuid.uuid4().hex[:12]}"
        for o in waiting:
            if o.trip_id != trip_id:
                await self.repos.orders.update(o.id, {"trip_id": trip_id})

    async def trip_orders(self, order: Order) -> list[Order]:
        """The orders of this order's trip (just this order when it has none), oldest first."""
        if not order.trip_id:
            return [order]
        found = await self.repos.orders.find(where=[("trip_id", "==", order.trip_id)], limit=20)
        return sorted(found, key=lambda o: (o.created_at, o.id)) or [order]

    async def issue_codes(self, order: Order) -> None:
        """The codes that a paid order is handed over with. They are made once, by whoever comes first: its payment, its
        way to the shop, or the sweep when the server stopped in between."""
        path = self.repos.codes_path(order.id)
        # A trip's orders reach the customer together: one delivery code for all of them (ADR-0031). Two servers can be
        # at it at the same moment, so the others are read where the code is written.
        together = [o.id for o in await self.trip_orders(order) if o.id != order.id]

        async def fn(tx: Transaction) -> None:
            if await tx.get(path) is not None:
                return
            shared = None
            for order_id in together:
                doc = await tx.get(self.repos.codes_path(order_id))
                shared = shared or (doc or {}).get("delivery_code")
            tx.create(
                path,
                {
                    "order_id": order.id,
                    "customer_id": order.customer_id,
                    "delivery_code": shared or new_code(),
                    "pickup_code": new_code(),
                    "attempts": 0,
                    "locked": False,
                },
            )

        await self.repos.store.run_transaction(fn)

    async def _notify_merchant(self, order: Order) -> None:
        """New order for the merchant, and the timer that refunds it if nobody confirms it."""
        name = f"Order {order.short_code}"
        if order.scheduled_for is not None:
            name += f" for {clock(order.scheduled_for)}"
        body = f"{name} · {format_naira(order.breakdown.subtotal_kobo)} paid. Confirm the order to start."
        if order.payment.split_to_business_kobo:
            share = format_naira(order.payment.split_to_business_kobo)
            body += f" Your {share} is on its way to your bank account (Paystack)."
        await self.notifier.notify_restaurant(
            order.restaurant_id,
            "Payment received",
            body,
            {"order_id": order.id},
            until=order.accept_by,
            once=f"{order.id}:new",
        )
        limits = (await self.limits.get()).shops
        answer = limits.accept_seconds or 0
        await self.tasks.enqueue(TASK_RESTAURANT_TIMEOUT, {"order_id": order.id}, delay_seconds=answer)
        await self.tasks.enqueue(
            TASK_WATCH_ORDER,
            {"order_id": order.id},
            delay_seconds=answer * limits.accept_alert_percent // 100 + 1,
        )

    async def cancel_by_customer(self, principal: Principal, order_id: str, reason: str | None) -> Order:
        order = await self.get(order_id)
        if order.customer_id != principal.uid:
            raise NotFound("Order not found")
        if order.is_leg:
            raise InvalidTransition("This is part of a waybill; cancel the waybill instead")
        if called_off(order):
            if cancelled_by(order) == "customer":
                return order  # the answer to their first tap was lost
            raise InvalidTransition("This order was cancelled already")
        reason = (reason or "Cancelled by customer").strip()[:300]
        if order.is_waybill and order.status == S.PAID:
            return await self._cancel_waybill(principal, order, reason)
        if order.status in (S.DRAFT, S.PENDING_PAYMENT):
            return await self.transition(
                order_id,
                S.CANCELLED,
                actor_type=A.CUSTOMER,
                actor_id=principal.uid,
                reason=reason,
                patch=lambda o: off("customer", reason),
            )

        def still(o: Order) -> None:
            if not customer_may_cancel(o, utcnow()):
                raise InvalidTransition(
                    "This order can no longer be cancelled in the app; please contact support"
                )

        # Everything back by itself while nobody has started work, or when we cannot find a rider
        # (domain/order_rules.py says until when).
        still(order)
        return await self.transition(
            order_id,
            S.REFUND_PENDING,
            actor_type=A.CUSTOMER,
            actor_id=principal.uid,
            reason=reason,
            patch=lambda o: off("customer", "no_rider" if waited_too_long(o) else reason),
            metadata=await self.all_back(
                order,
                lambda o: (
                    "no_rider"
                    if waited_too_long(o)
                    else "customer_cancelled"
                    if o.accepted_at is None
                    else "cancelled_after_accept"
                ),
            ),
            check=still,
        )

    async def all_back(
        self, order: Order, why: Callable[[Order], ReasonCode]
    ) -> Callable[[Order], dict[str, Any]]:
        """An order ends early and the customer gets the money back: what the refund rules say about it, for the order as
        it is at that moment."""
        rules, taken = await self._refund_rules(order)
        return lambda o: refund_meta(propose(o, why(o), rules, taken=taken), stage_of(o))

    async def _refund_rules(self, order: Order) -> tuple[RefundConfig, Taken]:
        return (await self.repos.get_pricing_config()).refunds, await self.payments.taken(order)

    async def refund_by_team(
        self,
        principal: Principal,
        order: Order,
        *,
        reason_code: ReasonCode | None,
        amount_kobo: int | None = None,
        liability: Liability | None = None,
        lines: Sequence[RefundLine] = (),
    ) -> Callable[[Order], dict[str, Any]]:
        """A refund that somebody of the team asks for; finance has to agree to it, whatever the rules say. Without an
        amount it is what the rules give for this reason. What comes back works it out for the order as it is at the moment
        of the step (the customer can take something off it just then), and was tried on `order`: what does not fit is
        said at once."""
        rules, taken = await self._refund_rules(order)

        def facts(o: Order) -> dict[str, Any]:
            left = sum(left_of(o, taken).values())
            ended = o.completed_at is not None
            if ended and o.version != order.version:  # with another refund `taken` would not be true any more
                raise Conflict("This order has just changed. Please look at it again")
            if reason_code is not None and reason_code not in reasons_for(o):
                raise ValidationFailed(
                    "Choose a reason that fits an order the customer has received"
                    if ended
                    else "Choose a reason that fits an order that is not finished yet",
                    details={"field": "reason_code"},
                )
            code = reason_code or why_it_ends(o)
            if not ended:
                if amount_kobo not in (None, left):
                    raise ValidationFailed(
                        "An order that is not completed yet is refunded in full: leave the amount empty",
                        details={"total_kobo": left, "refundable_kobo": left},
                    )
                plan = propose(o, code, rules, taken=taken, liability=liability)
            elif amount_kobo is None and reason_code is not None:
                plan = propose(o, code, rules, taken=taken, lines=lines, liability=liability)
                if left and not plan.amount_kobo:
                    raise ValidationFailed(
                        "The refund rules give nothing back for this reason. Enter an amount",
                        details={"field": "refund_amount_kobo", "refundable_kobo": left},
                    )
            else:
                plan = by_hand(
                    o, code, amount_kobo or left, rules, taken=taken, lines=lines, liability=liability
                )
            if ended and not plan.amount_kobo:
                raise ValidationFailed("This order was refunded already", details={"refundable_kobo": 0})
            return refund_meta(plan, stage_of(o), asked_by=principal.name or "")

        facts(order)
        return facts

    async def _cancel_waybill(self, principal: Principal, order: Order, reason: str) -> Order:
        """Full refund until the package is with a rider or at the hub; after that, support decides."""
        w = order.waybill
        assert w is not None
        leg = await self.repos.orders.get(w.first_mile_order_id) if w.first_mile_order_id else None
        if w.stage not in WITH_THE_SENDER or (
            leg is not None and leg.status not in (S.DRAFT, S.READY_FOR_PICKUP, S.CANCELLED)
        ):
            raise InvalidTransition(
                "A rider is on the way to collect your package; please contact support to cancel"
                if leg is not None and leg.status == S.RIDER_ASSIGNED
                else "Your package is already with a rider or at the hub; please contact support to cancel"
            )
        return await self.transition(
            order.id,
            S.REFUND_PENDING,
            actor_type=A.CUSTOMER,
            actor_id=principal.uid,
            reason=reason,
            patch=lambda o: off("customer", reason),
            metadata=await self.all_back(order, lambda _: "customer_cancelled"),
            check=lambda o: _expect(o, {S.PAID}),
        )

    async def edit_instructions(self, principal: Principal, order_id: str, given: dict[str, str]) -> Order:
        """The customer helps the rider find them: another gate, another phone. Orders of a trip go to one door, so it
        counts for all of them. `given`: the fields of the address to change; an empty text clears one."""
        order = await self.get(order_id)
        if order.customer_id != principal.uid:
            raise NotFound("Order not found")
        number = dialled(given["contact_phone"]) if "contact_phone" in given else None
        if number is not None and len(number.removeprefix("+")) < 10:
            raise ValidationFailed(
                "Give a phone number the rider can call", details={"field": "contact_phone"}
            )
        wanted = {field: text.strip() or None for field, text in given.items()}
        at_the_door = {  # the same for the person who gets a package
            **({"instructions": wanted["instructions"]} if "instructions" in wanted else {}),
            **({"phone": number} if number is not None else {}),
        }

        def change(o: Order) -> dict[str, Any] | None:
            if not may_edit_instructions(o):
                raise InvalidTransition("The delivery instructions of this order can no longer be changed")
            assert o.delivery_address is not None
            address = o.delivery_address.model_copy(update=wanted)
            if address == o.delivery_address:
                return None
            if o.parcel is None:
                return {"delivery_address": address}
            dropoff = o.parcel.dropoff.model_copy(update=at_the_door)
            return {"delivery_address": address, "parcel": o.parcel.model_copy(update={"dropoff": dropoff})}

        riders: set[str] = set()
        for each in await self.trip_orders(order):
            if each.id != order_id and not may_edit_instructions(each):
                continue
            saved, changed = await self.record(
                each.id, change, note="instructions_changed", actor_type=A.CUSTOMER, actor_id=principal.uid
            )
            if each.id == order_id:
                order = saved
            if changed and saved.rider_id and saved.status in MOVING:
                riders.add(saved.rider_id)
        for uid in riders:
            await self.notifier.notify_user(
                uid,
                "New delivery instructions",
                f"The customer of order {order.short_code} changed the delivery instructions. Please read them again",
                {"order_id": order.id},
                kind=Notice.JOB,
            )
        return order

    async def dispute(self, principal: Principal, order_id: str, reason: str) -> Order:
        order = await self.get(order_id)
        if order.customer_id != principal.uid:
            raise NotFound("Order not found")
        if order.is_leg:
            raise InvalidTransition("This is part of a waybill; raise the issue on the waybill")
        until = dispute_deadline(order)
        if until is not None and utcnow() > until:
            hours = round((until - (order.completed_at or until)).total_seconds() / 3600) or 48
            raise InvalidTransition(f"Disputes must be raised within {hours} hours of delivery")
        return await self.transition(
            order_id, S.DISPUTED, actor_type=A.CUSTOMER, actor_id=principal.uid, reason=reason
        )

    async def last_step(self, order_id: str, status: OrderStatus) -> OrderEvent | None:
        """How it got to this status the last time."""
        return _step_to(status, await self._events(order_id))

    async def _events(self, order_id: str) -> list[OrderEvent]:
        return await self.repos.order_events.find(
            where=[("order_id", "==", order_id)], order_by=[("at", "asc")]
        )

    async def _did_so(
        self, principal: Principal, order: Order, to: OrderStatus, reason: str | None = None
    ) -> bool:
        """Whether this is the step this person took last, with nobody else taking one since. On a weak connection the
        answer to a tap gets lost, and they tap again: that is no mistake to tell them about."""
        steps = [
            e
            for e in await self._events(order.id)
            if e.from_status != e.to_status and e.actor_type != A.SYSTEM
        ]
        return bool(
            steps
            and (steps[-1].to_status, steps[-1].actor_id) == (to, principal.uid)
            and reason in (None, steps[-1].reason)
        )

    # ============================================================================ payment hooks
    async def on_payment_succeeded(self, payload: dict[str, Any]) -> None:
        order_id = str(payload["order_id"])
        order = await self.get(order_id)
        paid_at = payload.get("paid_at") or utcnow().isoformat()
        payment_patch = {
            "payment": to_doc(
                PaymentSummary(
                    provider=payload.get("provider"),
                    reference=payload.get("reference"),
                    status="paid",
                    paid_at=datetime.fromisoformat(str(paid_at)),
                    split_to_business_kobo=int(payload.get("split_amount_kobo") or 0),
                )
            )
        }
        reference = payload.get("reference")
        if order.status == S.CANCELLED or (
            order.status not in (S.DRAFT, S.PENDING_PAYMENT) and order.payment.reference != reference
        ):
            # Paid after the order was cancelled/expired, or a second payment for an order that is already paid
            # (another gateway, or a payment page opened earlier) → refund this payment automatically.
            await self.emitter.emit(
                "payment.orphaned",
                {
                    "order_id": order_id,
                    "payment_id": payload.get("payment_id"),
                    **_whole_payment(order, int(payload["amount_kobo"])),
                },
            )
            return
        if order.status in NOT_PAID and payload.get("payment_id"):
            left = await self.payments.left_of(str(reference))
            if left is not None and left < int(payload["amount_kobo"]):
                # Their bank took it back before we heard of it. The order can still be paid, or its time runs out.
                logger.warning(
                    "a payment went back before its order heard of it",
                    extra={"extra_fields": {"order_id": order_id}},
                )
                return
        if order.status == S.DRAFT:
            order = await self.transition(
                order_id, S.PENDING_PAYMENT, actor_type=A.SYSTEM, actor_id="payments"
            )
        if order.status == S.PENDING_PAYMENT:
            if int(payload["amount_kobo"]) != order.breakdown.total_kobo:
                logger.error(
                    "paid amount differs from order total", extra={"extra_fields": {"order_id": order_id}}
                )
                return
            order = await self.transition(
                order_id,
                S.PAID,
                actor_type=A.SYSTEM,
                actor_id="payments",
                patch=lambda o: {**payment_patch, **_after_payment(o, utcnow())},
                metadata={"reference": payload.get("reference")},
            )
        if order.status == S.PAID:
            await self.issue_codes(order)
        if order.status == S.PAID and order.is_parcel:
            await self._schedule_parcel_release(order)
            return
        if order.status == S.PAID and order.is_waybill:
            # Rider pickup or hub drop-off is arranged by WaybillService (after the codes above exist).
            await self.emitter.emit("waybill.paid", {"order_id": order_id})
            return
        if order.status == S.PAID:
            # A scheduled order waits, paid, until the shop has to start on it.
            wait = int((order.release_at - utcnow()).total_seconds()) if order.release_at else 0
            if wait > 60:
                await self.tasks.enqueue(TASK_SCHEDULED_RELEASE, {"order_id": order_id}, delay_seconds=wait)
            else:
                await self._send_to_shop(order)

    async def release_scheduled(self, payload: dict[str, Any]) -> None:
        """Task handler: it is time for the shop to start on a scheduled order."""
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order is None or order.status != S.PAID or order.is_parcel or order.is_waybill:
            return  # cancelled meanwhile, or sent already (task retries are harmless)
        await self._send_to_shop(order)

    async def _send_to_shop(self, order: Order) -> None:
        await self.issue_codes(order)  # a server that stopped right after the payment did not make them
        now = utcnow()
        answer = timedelta(seconds=(await self.limits.get()).shops.accept_seconds or 0)
        order = await self.transition(
            order.id,
            S.SUBMITTED_TO_RESTAURANT,
            actor_type=A.SYSTEM,
            actor_id="payments",
            patch={"submitted_at": now, "accept_by": now + answer},
        )
        await self._notify_merchant(order)

    async def not_sent_on(self, grace: timedelta) -> list[tuple[Order, datetime]]:
        """Paid orders that should be with the shop, or looking for a rider, for this long already, and since when."""
        cutoff = utcnow() - grace
        verticals = [
            v.value for v in Vertical if v != Vertical.WAYBILL
        ]  # a waybill stays paid while it waits
        paid = await self.repos.orders.find(  # those for the next days are among them: none may be left out
            where=[("status", "==", S.PAID.value), ("vertical", "in", verticals)], limit=5_000
        )
        waiting = []
        for order in paid:
            due = order.release_at
            if order.is_parcel and order.scheduled_for is not None:
                due = order.scheduled_for - PARCEL_DISPATCH_LEAD
            since = max(order.updated_at, due or order.updated_at)
            if since <= cutoff:
                waiting.append((order, since))
        return waiting

    async def send_on_overdue(self, grace: timedelta = timedelta(minutes=2)) -> int:
        """Those whose timer was lost, or where the server stopped between taking the payment and passing them on. The sweep
        job calls this (safe to repeat)."""
        sent = 0
        for order, _ in await self.not_sent_on(grace):
            sent += await self._try(self.release_parcel if order.is_parcel else self.release_scheduled, order)
        return sent

    async def _reserve_voucher(self, tx: Transaction, order: Order) -> None:
        """Count the order's voucher as used, in the transaction that creates the order. Counting it only once
        the order was paid let one voucher go on any number of orders opened before the first was paid. The
        voucher's limits are enforced here; `_release_voucher` gives it back if the order comes to nothing."""
        code = order.breakdown.voucher_code
        if not code:
            return
        used_path = f"vouchers/{code}/redemptions/{order.customer_id}"
        vdoc = await tx.get(f"vouchers/{code}")
        used = await tx.get(used_path) or {}
        if vdoc is None:
            raise VoucherInvalid("Voucher code not recognised")
        voucher = Voucher.model_validate(vdoc)
        holding = list(used.get("order_ids", []))
        if order.id in holding:
            return
        if int(used.get("count", 0)) >= voucher.per_customer_limit:
            raise VoucherInvalid("You have already used this voucher")
        if voucher.usage_limit is not None and voucher.used_count >= voucher.usage_limit:
            raise VoucherInvalid("This voucher has been fully redeemed")
        tx.update(f"vouchers/{code}", {"used_count": voucher.used_count + 1})
        tx.set(
            used_path,
            {
                "count": int(used.get("count", 0)) + 1,
                "last_order_id": order.id,
                "order_ids": [*holding, order.id],
            },
        )

    async def _release_voucher(self, tx: Transaction, order: Order) -> None:
        """Give an order's voucher back (see `_frees_voucher`). Only an order that holds it gives it back, so it is never
        handed back twice."""
        code = order.breakdown.voucher_code
        if not code:
            return
        used_path = f"vouchers/{code}/redemptions/{order.customer_id}"
        vdoc = await tx.get(f"vouchers/{code}")
        used = await tx.get(used_path) or {}
        holding = list(used.get("order_ids", []))
        if order.id not in holding:
            return
        tx.set(
            used_path,
            {
                **used,
                "count": max(0, int(used.get("count", 0)) - 1),
                "order_ids": [oid for oid in holding if oid != order.id],
            },
        )
        if vdoc is not None:
            tx.update(f"vouchers/{code}", {"used_count": max(0, int(vdoc.get("used_count", 0)) - 1)})

    async def on_refund_over(self, payload: dict[str, Any]) -> None:
        """A refund came to an end: it was paid back, finance refused it, or it was called off as the money was gone."""
        order_id, why = payload.get("order_id"), payload.get("reason_code")
        if not order_id or why == SMALLER_ORDER:
            return  # money that came for no order, or for something that was sold out: the price says so already
        if why == "chargeback":
            await self._charged_back(str(order_id), int(payload["amount_kobo"]))
        await self.refunds_over(str(order_id), payload)

    async def refunds_over(self, order_id: str, ended: Mapping[str, Any] | None = None) -> bool:
        """An order that waits for its refund goes on when the last part of that has ended; `ended`: the event about it. How
        much went back is looked up and not taken from the event: two parts of a group's bill can end at the same moment.
        An order that never arrived and was not paid back in full goes to review: our team asks for the refund again, or
        completes the order if it did arrive (it cannot go back to the shop or the rider, who were told it is off)."""
        order = await self.get(order_id)
        if order.status != S.REFUND_PENDING:
            return False
        event, on_record = await self._refund_asked(order)
        if not on_record:
            return False
        money = await self.payments.gone_back(order)
        if money.under_way:
            return False
        if money.in_full:
            to = S.REFUNDED
            if event is not None:
                await self.payments.make_good(order.id, event.id, event.metadata)
        elif order.completed_at is None and (money.ended or not money.amount_kobo):
            to = S.DISPUTED
        else:
            to = S.PARTIALLY_REFUNDED if money.amount_kobo else S.COMPLETED
        patch: dict[str, Any] = {"refund_total_kobo": money.amount_kobo}
        if money.amount_kobo:
            patch["payment.status"] = "refunded" if money.in_full else "partially_refunded"
        ended = ended or {}
        refused = ended.get("decided_by") if to in (S.COMPLETED, S.DISPUTED) else None
        facts = {"refund_id": ended["refund_id"]} if ended.get("refund_id") else {}
        more = money.amount_kobo > order.refund_total_kobo
        if order.completed_at is not None and ended.get("decided_by") and not more:
            facts["refund_refused"] = True  # or the history would tell of a refund that nobody gets
        try:
            await self.transition(
                order.id,
                to,
                actor_type=A.STAFF if refused else A.SYSTEM,
                actor_id=str(refused or "payments"),
                reason=str(ended.get("note") or "Refund rejected") if refused else None,
                patch=patch,
                metadata=facts or None,
            )
        except InvalidTransition:
            if (await self.get(order_id)).status == S.REFUND_PENDING:
                raise
            return False  # the last two parts ended at the same moment, and the other one moved it on
        return True

    async def _refund_asked(self, order: Order) -> tuple[OrderEvent | None, bool]:
        """The step that asked for the refund an order waits for, and whether all of that is on record."""
        events = await self.repos.order_events.find(
            where=[("order_id", "==", order.id)], order_by=[("at", "asc")]
        )
        event = _step_to(S.REFUND_PENDING, events)
        wanted = int(event.metadata.get("refund_amount_kobo") or 0) if event else 0
        if event is None or not wanted:
            return event, True
        return event, await self.payments.refund_on_record(order, event.id, wanted)

    async def _charged_back(self, order_id: str, amount_kobo: int) -> None:
        """The customer's bank took the money back. The order stays as it is, but it says how much went back; the points that it
        brought go in proportion, as with a refund."""
        back = (await self.payments.gone_back(await self.get(order_id))).amount_kobo
        await self.record(
            order_id,
            lambda o: {"refund_total_kobo": back} if back != o.refund_total_kobo else None,
            note="charged_back",
            actor_type=A.SYSTEM,
            actor_id="payments",
            amount_kobo=amount_kobo,
        )
        await self.emitter.emit("order.charged_back", {"order_id": order_id})

    async def expire_unpaid(self, payload: dict[str, Any]) -> None:
        """The time to pay is over. An order that was paid goes on, also when we only find out now, or its event is still on
        the way. The others end. After a day every one does: money that still comes goes back by itself."""
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order is None or order.status not in NOT_PAID:
            return
        wait = order.created_at > utcnow() - ASK_ABOUT_PAYMENT_FOR
        try:
            paid = await self.payments.arrived_for(order)
        except Exception:
            if wait:  # the payment company does not say whether it was paid: we ask again
                raise
            logger.exception("payment not checked", extra={"extra_fields": {"order_id": order.id}})
            paid = []
        shares = [p for p in paid if p.topic == "group_share.paid"]
        if wait and shares and sum(p.kobo for p in shares) >= order.breakdown.total_kobo:
            for (
                share
            ) in shares:  # the group sees for itself whose they are; the sweep looks whether that was enough
                await self.emitter.emit(share.topic, share.payload)
            return
        if paid and not shares:
            await self.on_payment_succeeded(paid[0].payload)
        order = await self.get(order.id)
        if order.status not in NOT_PAID:
            return
        await self.transition(
            order.id,
            S.CANCELLED,
            actor_type=A.SYSTEM,
            actor_id="scheduler",
            reason="Payment not completed in time",
            patch=lambda o: off("system", "payment_timeout"),
        )

    # ============================================================================ package delivery
    async def create_parcel_order(
        self,
        principal: Principal,
        quote_id: str,
        *,
        parcels: Any,
        channel: Literal["app", "web", "ai_agent", "whatsapp", "admin"] = "app",
    ) -> Order:
        """Create a courier order from a parcel quote (idempotent per quote, re-priced like food orders)."""
        quote = await parcels.get_quote(principal, quote_id)
        if quote.order_id:
            return await self.get(quote.order_id)
        await self.blocks.ensure_may_order(
            principal.uid, phones=[principal.phone, quote.details.pickup.phone], emails=[principal.email]
        )
        now = utcnow()
        if quote.expires_at < now:
            raise QuoteExpired("Your price quote expired; please get a new price")
        from ..domain.models import ParcelQuoteRequest

        d = quote.details
        result, *_ = await parcels.price(
            ParcelQuoteRequest(
                pickup=d.pickup,
                dropoff=d.dropoff,
                size=d.size,
                category=d.category,
                description=d.description,
                declared_value_kobo=d.declared_value_kobo,
                scheduled_for=quote.scheduled_for,
            ),
            now=now,
            route=RouteEstimate(
                distance_km=quote.road_distance_km or 0.0,
                duration_minutes=0,
                source=quote.route_source or "estimate",
            ),
        )
        if result.breakdown.total_kobo != quote.breakdown.total_kobo:
            raise PriceChanged(
                "Delivery prices changed since your quote; please review the new price",
                details={
                    "quoted_total_kobo": quote.breakdown.total_kobo,
                    "new_total_kobo": result.breakdown.total_kobo,
                },
            )
        order_id = uuid.uuid4().hex
        pickup, dropoff = d.pickup, d.dropoff
        order = Order(
            id=order_id,
            short_code=await unused_code(self.repos.orders, "short_code"),
            vertical=Vertical.PARCEL,
            customer_id=principal.uid,
            customer_name=principal.name,
            customer_phone=dialled(principal.phone or pickup.phone),
            restaurant_id=PARCEL_MERCHANT_ID,
            restaurant_name=f"Package from {pickup.name}",
            restaurant_location=pickup.location,
            restaurant_address=", ".join(x for x in (pickup.line1, pickup.area, pickup.city) if x),
            status=S.DRAFT,
            fulfillment=Fulfillment.DELIVERY,
            lines=[],
            breakdown=quote.breakdown,
            settlement=quote.settlement,
            delivery_address=DeliveryAddress(
                label=f"Recipient: {dropoff.name}"[:40],
                line1=dropoff.line1,
                area=dropoff.area,
                city=dropoff.city,
                state=dropoff.city,
                location=dropoff.location,
                instructions=dropoff.instructions,
                contact_phone=dropoff.phone,
            ),
            distance_km=quote.distance_km,
            scheduled_for=quote.scheduled_for,
            quote_id=quote.id,
            travel_minutes=quote.travel_minutes,
            estimated_delivery_at=quote.estimated_delivery_at,
            channel=channel,
            parcel=d,
            created_at=now,
            updated_at=now,
        )
        event = OrderEvent(
            id=uuid.uuid4().hex,
            order_id=order_id,
            from_status=None,
            to_status=S.DRAFT,
            actor_type=A.CUSTOMER,
            actor_id=principal.uid,
            at=now,
            metadata={"channel": channel, "vertical": "parcel"},
        )

        async def fn(tx: Transaction) -> str:
            qdata = await tx.get(f"parcel_quotes/{quote.id}")
            if qdata and qdata.get("order_id"):
                return str(qdata["order_id"])
            tx.update(f"parcel_quotes/{quote.id}", {"order_id": order_id})
            tx.create(f"orders/{order_id}", to_doc(order))
            tx.create(f"order_events/{event.id}", to_doc(event))
            return order_id

        created_id = await self.repos.store.run_transaction(fn)
        if created_id != order_id:
            return await self.get(created_id)
        await self.tasks.enqueue(TASK_UNPAID_EXPIRY, {"order_id": order_id}, delay_seconds=self.unpaid_ttl)
        return order

    async def _schedule_parcel_release(self, order: Order) -> None:
        """Paid parcel: look for a rider now, or shortly before the scheduled pickup time."""
        if order.scheduled_for is not None:
            start_at = order.scheduled_for - PARCEL_DISPATCH_LEAD
            delay = int((start_at - utcnow()).total_seconds())
            if delay > 60:
                await self.tasks.enqueue(TASK_PARCEL_RELEASE, {"order_id": order.id}, delay_seconds=delay)
                return
        await self.release_parcel({"order_id": order.id})

    async def release_parcel(self, payload: dict[str, Any]) -> None:
        """Task handler: a paid parcel becomes ready for pickup, which starts rider dispatch."""
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order is None or not order.is_parcel or order.status != S.PAID:
            return  # cancelled/refunded meanwhile, or already released (task retries are harmless)

        def only_paid_parcels(o: Order) -> None:
            if not o.is_parcel:
                raise InvalidTransition("Only package deliveries skip the merchant")
            _expect(o, {S.PAID})

        await self.issue_codes(order)
        now = utcnow()
        at = order.estimated_delivery_at
        if order.scheduled_for is None or at is None:  # one for later is collected at its time, as quoted
            at = await self.arrivals.without_rider([order.model_copy(update={"ready_at": now})], now)
        await self.transition(
            order.id,
            S.READY_FOR_PICKUP,
            actor_type=A.SYSTEM,
            actor_id="parcels",
            patch={
                "ready_at": now,
                "estimated_delivery_at": at,
                "promised_delivery_at": at,
                "told_delivery_at": at,
            },
            check=only_paid_parcels,
        )

    # ============================================================================ customer summary
    async def summary_for_customer(self, uid: str) -> dict[str, Any]:
        """Totals across everything a customer has paid for (amounts net of refunds, integer kobo). Of a bill that friends
        split it is their own share, whoever placed the order."""
        orders = await self.repos.orders.find(where=[("customer_id", "==", uid)], limit=5000)
        shares = await self.payments.shares_paid_by(uid)
        own = {o.id for o in orders}
        with_friends = await self.repos.orders.get_many(
            [order_id for order_id in shares if order_id not in own]
        )
        paid = [
            o
            for o in (*orders, *with_friends.values())
            if o.payment.status in ("paid", "refunded", "partially_refunded")
        ]
        went = {
            o.id: shares.get(o.id, (0, 0))
            if o.payment.provider == "group"
            else (o.breakdown.total_kobo, o.refund_total_kobo)
            for o in paid
        }
        by_vertical: dict[str, dict[str, int]] = {v.value: {"orders": 0, "spent_kobo": 0} for v in Vertical}
        favourite: dict[str, tuple[str, int]] = {}
        now = utcnow()
        month_spent = 0
        for o in paid:
            gave, back = went[o.id]
            net = max(0, gave - back)
            bucket = by_vertical[o.vertical.value]
            bucket["orders"] += 1
            bucket["spent_kobo"] += net
            if o.created_at.year == now.year and o.created_at.month == now.month:
                month_spent += net
            if not o.is_parcel:
                name, count = favourite.get(o.restaurant_id, (o.restaurant_name, 0))
                favourite[o.restaurant_id] = (name, count + 1)
        fav = max(favourite.items(), key=lambda kv: kv[1][1], default=None)
        in_progress = sum(1 for o in orders if o.status in ACTIVE_FULFILMENT)
        return {
            "orders_count": len(paid),
            "completed_count": sum(1 for o in paid if o.status == S.COMPLETED),
            "in_progress_count": in_progress,
            "total_spent_kobo": sum(b["spent_kobo"] for b in by_vertical.values()),
            "this_month_spent_kobo": month_spent,
            "refunded_kobo": sum(back for _, back in went.values()),
            "by_vertical": by_vertical,
            "favourite_merchant": None
            if fav is None
            else {"id": fav[0], "name": fav[1][0], "orders": fav[1][1]},
            "first_order_at": min((o.created_at for o in paid), default=None),
            "last_order_at": max((o.created_at for o in paid), default=None),
        }

    # ============================================================================ restaurant flows
    def shop_actor(self, principal: Principal, order: Order) -> tuple[ActorType, str]:
        if principal.can_on_restaurant(order.restaurant_id, "orders"):
            return A.RESTAURANT, principal.uid
        if principal.can(Permission.ORDERS_INTERVENE):
            return A.STAFF, principal.uid
        raise PermissionDenied("You do not have access to this shop's orders")

    async def for_the_shop(
        self, principal: Principal, order: Order, action: str, reason: str | None, **facts: Any
    ) -> None:
        """The team did something in the shop's place, or moved an order: on record with who and why."""
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action=f"order.{action}",
            resource_type="order",
            resource_id=order.id,
            details={"code": order.short_code, "reason": reason, **facts},
        )

    async def accept(
        self, principal: Principal, order_id: str, prep_minutes: int, *, reason: str | None = None
    ) -> Order:
        if not 1 <= prep_minutes <= 180:
            raise ValidationFailed("Preparation time must be between 1 and 180 minutes")
        order = await self.get(order_id)
        actor, actor_id = self.shop_actor(principal, order)
        if order.accepted_at is not None and await self._did_so(principal, order, S.RESTAURANT_ACCEPTED):
            return order
        if actor == A.STAFF:
            reason = reason or "Accepted on behalf of restaurant"
        now = utcnow()
        free = (await self.limits.get()).cancellations.free_minutes_after_accept
        accepted = {"accepted_at": now, "prep_minutes": prep_minutes, "prep_promised_minutes": prep_minutes}
        at, others = await self.arrivals.after(order, {**accepted, "status": S.RESTAURANT_ACCEPTED}, now)
        accepted["cancel_until"] = now + timedelta(minutes=free) if free else None
        accepted.update(estimated_delivery_at=at, promised_delivery_at=at, told_delivery_at=at)
        order = await self.transition(
            order_id,
            S.RESTAURANT_ACCEPTED,
            actor_type=actor,
            actor_id=actor_id,
            reason=reason,
            patch=accepted,
            metadata={"prep_minutes": prep_minutes},
        )
        if at is not None:
            await self.arrivals.promise(others, at)
        if actor == A.STAFF:
            await self.for_the_shop(principal, order, "accepted_for_shop", reason, minutes=prep_minutes)
        return order

    async def more_time(
        self, principal: Principal, order_id: str, minutes: int, seen: datetime | None = None
    ) -> Order:
        """The shop needs longer than it said. The customer, the rider and the search for one hear of it. `seen`: until when
        the order was to be ready on the screen where somebody asked for more. If that has changed since, the button was
        pressed twice, or a colleague was faster: nothing more is added."""
        if not 1 <= minutes <= 60:
            raise ValidationFailed("Add between 1 and 60 minutes", details={"field": "minutes"})
        order = await self.get(order_id)
        actor, actor_id = self.shop_actor(principal, order)
        most = (await self.limits.get()).shops.more_time_max_minutes
        now = utcnow()

        def change(o: Order) -> dict[str, Any] | None:
            due = ready_by(o)
            if due is None or o.accepted_at is None or not shop_actions(o)["more_time"]:
                raise InvalidTransition("This order is not being prepared any more")
            if seen is not None and abs(due - seen) > timedelta(seconds=1):
                return None
            # Past its time already: it needs these minutes from now.
            until = max(due, now) + timedelta(minutes=minutes)
            needed = math.ceil((until - o.accepted_at).total_seconds() / 60)
            if needed - (o.prep_promised_minutes or o.prep_minutes or 0) > most:
                raise ValidationFailed(
                    f"You can add at most {most} minutes. If it takes longer, tell the customer that you can't "
                    "fulfil the order.",
                    details={"field": "minutes", "most": most},
                )
            return {"prep_minutes": needed, "updated_at": now}

        order, changed = await self.record(
            order_id, change, note="more_time", actor_type=actor, actor_id=actor_id, minutes=minutes
        )
        if not changed:
            return order
        await self.arrivals.renew(order, tell=True)
        due = ready_by(order)
        if order.rider_id and due is not None:
            await self.notifier.notify_user(
                order.rider_id,
                "The shop needs more time",
                f"{order.restaurant_name} needs {minutes} more minutes for order {order.short_code}. "
                f"It should be ready at about {clock(due)}",
                {"order_id": order.id},
                kind=Notice.JOB,
            )
        await self.emitter.emit("order.more_time", {"order_id": order.id, "minutes": minutes})
        return await self.get(order_id)

    async def reject(
        self,
        principal: Principal,
        order_id: str,
        reason: str,
        *,
        sold_out_item_ids: Sequence[str] = (),
    ) -> Order:
        """The shop cannot fulfil it: when it arrives, or later on (sold out, no power) until a rider has collected it.
        `sold_out_item_ids`: what it has no more of; it is switched off on the menu."""
        order = await self.get(order_id)
        actor, actor_id = self.shop_actor(principal, order)
        ordered = {line.item_id for line in order.lines}
        sold_out = [i for i in dict.fromkeys(sold_out_item_ids) if i in ordered]
        if sold_out:
            require_restaurant(principal, order.restaurant_id, "menu", "menu_availability")
        if called_off(order) and await self._did_so(principal, order, S.REFUND_PENDING, reason):
            await self.off_the_menu(sold_out)  # the first time may have ended before this
            return order
        all_back = await self.all_back(
            order, lambda o: "shop_rejected" if o.accepted_at is None else "shop_cannot_fulfil"
        )
        order = await self.transition(
            order_id,
            S.REFUND_PENDING,
            actor_type=actor,
            actor_id=actor_id,
            reason=reason,
            patch=lambda o: {
                **off("restaurant" if actor == A.RESTAURANT else "staff", reason),
                # What is gone is not given back to the count (services/stock.py).
                **(
                    {"stock_taken": {k: n for k, n in o.stock_taken.items() if k not in sold_out}}
                    if sold_out and o.stock_taken
                    else {}
                ),
            },
            metadata=lambda o: {
                **all_back(o),
                **({"sold_out_item_ids": sold_out} if sold_out else {}),
            },
            check=lambda o: _expect(o, {S.SUBMITTED_TO_RESTAURANT, *AT_THE_SHOP}),
        )
        await self.off_the_menu(sold_out)
        if actor == A.STAFF:
            await self.for_the_shop(principal, order, "rejected_for_shop", reason, sold_out=sold_out)
        return order

    async def off_the_menu(self, item_ids: Sequence[str]) -> None:
        """A shop has no more of these."""
        for item in (await self.repos.items.get_many(item_ids)).values() if item_ids else ():
            if item.is_available or item.stock_left:
                none_left = {"stock_left": 0} if item.stock_left is not None else {}
                await self.repos.items.update(item.id, {**availability(False), **none_left})

    async def back_on_the_menu(self, item_id: str, stock_left: int | None) -> None:
        """That was a mistake: there are as many as before. What somebody has set on the menu since then stays."""
        item = await self.repos.items.get(item_id)
        off = None if stock_left is None else 0
        if item is None or item.is_available or item.sold_out_until or item.stock_left != off:
            return
        count = {} if stock_left is None else {"stock_left": stock_left}
        await self.repos.items.update(item.id, {**availability(True), **count})

    async def mark_preparing(
        self, principal: Principal, order_id: str, *, reason: str | None = None
    ) -> Order:
        order = await self.get(order_id)
        actor, actor_id = self.shop_actor(principal, order)
        # Pressed twice, or it is further already: from there "preparing" would mean that the rider is gone.
        further = AT_THE_SHOP - {S.RESTAURANT_ACCEPTED}
        if order.status in further:
            return order
        try:
            return await self.transition(
                order_id,
                S.PREPARING,
                actor_type=actor,
                actor_id=actor_id,
                reason=None if actor == A.RESTAURANT else reason or "Updated by staff",
                check=lambda o: _expect(o, {S.RESTAURANT_ACCEPTED}),
            )
        except InvalidTransition:
            order = await self.get(order_id)
            if order.status in further:  # a rider took it at the same moment
                return order
            raise

    async def mark_ready(
        self,
        principal: Principal,
        order_id: str,
        *,
        checked_lines: Sequence[int] | None = None,
        reason: str | None = None,
    ) -> Order:
        """`checked_lines`: which items the shop ticked while it packed them (positions in the order)."""
        order = await self.get(order_id)
        actor, actor_id = self.shop_actor(principal, order)
        now = utcnow()
        done: dict[str, Any] = {"ready_at": now, "updated_at": now}
        if checked_lines is not None:
            done["checked_lines"] = sorted({i for i in checked_lines if 0 <= i < len(order.lines)})

        async def fn(tx: Transaction) -> tuple[Order, OrderStatus, OrderEvent | None]:
            data = await tx.get(f"orders/{order_id}")
            if data is None:
                raise NotFound("Order not found")
            order = Order.model_validate(data)
            if order.ready_at is not None and order.status in AT_THE_SHOP:
                return order, order.status, None  # pressed twice
            if order.status == S.RIDER_ASSIGNED:  # the rider is on the way: ready, without a new status
                _change_guard(order, S.READY_FOR_PICKUP, actor)
                updates = done
                event = OrderEvent.note(order, "ready", actor_type=actor, actor_id=actor_id, at=now)
                if actor != A.RESTAURANT:
                    event = event.model_copy(update={"reason": reason})
            else:
                updates, event = self.build_transition(
                    order,
                    S.READY_FOR_PICKUP,
                    actor_type=actor,
                    actor_id=actor_id,
                    reason=None if actor == A.RESTAURANT else reason or "Updated by staff",
                    patch=done,
                    now=now,
                )
            self.write_transition(tx, order_id, updates, event)
            return Order.model_validate({**order.model_dump(), **updates}), order.status, event

        order, previous, event = await self.repos.store.run_transaction(fn)
        if event is not None and order.status == S.READY_FOR_PICKUP:
            await self.after_transition(order, previous, event)
        elif order.status == S.RIDER_ASSIGNED and order.rider_id and not _known_ready(order):
            await self.notifier.notify_user(  # also when it is pressed again: the first time may have ended here
                order.rider_id,
                "Order ready",
                f"Order {order.short_code} is ready",
                {"order_id": order_id},
                kind=Notice.JOB,
                once=f"{order_id}:ready",
            )
        if event is not None:
            await self.arrivals.renew(order)
        return order

    async def complete_pickup(self, principal: Principal, order_id: str, code: str) -> Order:
        order = await self.get(order_id)
        actor, actor_id = self.shop_actor(principal, order)
        if order.fulfillment != Fulfillment.PICKUP:
            raise InvalidTransition("Only pickup orders are handed over at the counter")
        if order.status == S.COMPLETED:
            return order  # the answer to their first tap was lost
        await self.verify_code(order_id, "pickup_code", code, ask=ASK_CUSTOMER)
        now = utcnow()
        return await self.transition(
            order_id,
            S.COMPLETED,
            actor_type=actor,
            actor_id=actor_id,
            reason=None if actor == A.RESTAURANT else "Handover by staff",
            patch={**await self._completed(now), "picked_up_at": now},
        )

    async def restaurant_timeout(self, payload: dict[str, Any]) -> None:
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order is None or order.status != S.SUBMITTED_TO_RESTAURANT:
            return
        await self.transition(
            order.id,
            S.REFUND_PENDING,
            actor_type=A.SYSTEM,
            actor_id="scheduler",
            reason="The shop did not answer in time",
            patch=lambda o: off("system", "restaurant_timeout"),
            metadata=await self.all_back(order, lambda _: "shop_timeout"),
        )

    async def _completed(self, now: datetime) -> dict[str, Any]:
        """Fields of an order that is completed now: until when the customer can say that something is wrong."""
        hours = (await self.limits.get()).cancellations.dispute_hours
        return {"completed_at": now, "dispute_until": now + timedelta(hours=hours)}

    # ============================================================================ rider flows
    async def rider_order(self, principal: Principal, order_id: str, *, claims: Claim | None = None) -> Order:
        """The rider's own delivery. One they had before is somebody else's now: they are told, and when they say that
        they `claims` ("collected", "delivered") it, our team is told too."""
        order = await self.get(order_id)
        if order.rider_id == principal.uid:
            return order
        had = await self.repos.assignments.find(
            where=[("order_id", "==", order_id), ("rider_id", "==", principal.uid)], limit=20
        )
        if not any(a.accepted_at or a.status == AssignmentStatus.ACCEPTED for a in had):
            raise NotFound("Order not found")  # they were asked at most
        if claims:
            await self._rider_says(order_id, principal.uid, claims)
        raise NotYourDelivery(
            "This delivery is no longer yours. If you have the order with you, stay where you are: our team "
            "will call you."
            if claims
            else "This delivery is no longer yours."
        )

    async def _rider_says(self, order_id: str, rider_uid: str, claims: Claim) -> None:
        """Our team has to know who has an order that should not go on."""
        await self.emitter.emit(
            "rider.claims_order", {"order_id": order_id, "rider_id": rider_uid, "claims": claims}
        )

    @asynccontextmanager
    async def _unless_stopped(
        self, principal: Principal, order_id: str, claims: Claim
    ) -> AsyncIterator[None]:
        """A rider's step with an order that was stopped before we heard of it is refused, and our team is told."""
        try:
            yield
        except OrderStopped:
            await self._rider_says(order_id, principal.uid, claims)
            raise

    async def rider_arrived(
        self,
        principal: Principal,
        order_id: str,
        where: Literal["shop", "door"],
        *,
        noticed: datetime | None = None,
    ) -> Order:
        """The rider is at the shop (or the sender's), or outside the customer's door. They say so, or their position does
        (since `noticed`)."""
        order = await self.rider_order(principal, order_id)
        field, wanted = (
            ("arrived_at_shop_at", {S.RIDER_ASSIGNED})
            if where == "shop"
            else ("arrived_at_door_at", {S.PICKED_UP, S.IN_TRANSIT})
        )
        if getattr(order, field) is not None:
            return order  # said already
        now = utcnow()

        def change(o: Order) -> dict[str, Any] | None:
            _rider_check(o, principal.uid)
            _expect(o, wanted)
            return None if getattr(o, field) is not None else {field: noticed or now}

        there = [order_id]
        if where == "door":  # a trip's orders are brought to one door, together
            there += [
                o.id
                for o in await self.trip_orders(order)
                if o.id != order_id and o.rider_id == principal.uid and o.status in wanted
            ]
        news = False
        for oid in there:
            saved, first = await self.record(
                oid,
                change,
                note=f"arrived_at_{where}",
                actor_type=A.RIDER,
                actor_id=principal.uid,
                rider_name=order.rider_name,
                noticed=noticed is not None,
            )
            if oid == order_id:
                order, news = saved, first
        if news and not order.is_leg:
            if where == "door":
                await self._tell(
                    order,
                    rider_outside(order),
                    once=f"outside:{order.assignment_id}",
                    until=now + timedelta(minutes=10),
                    also=(Way.SMS,),
                )
            elif order.is_parcel:
                await self._tell(order, rider_at_sender(order), once=f"at-sender:{order.assignment_id}")
            else:
                await self.notifier.notify_restaurant(
                    order.restaurant_id, *rider_at_shop(order), {"order_id": order.id}
                )
        return order

    async def _tell(
        self,
        order: Order,
        news: tuple[str, str],
        *,
        once: str,
        until: datetime | None = None,
        also: Collection[Way] = (),
    ) -> None:
        """News for the customer between two steps, a single time per order and `once`."""
        await self.notifier.notify_user(
            order.customer_id,
            *news,
            {"order_id": order.id, "status": order.status.value},
            kind=Notice.ORDER,
            once=f"{order.id}:{once}",
            until=until,
            also=also,
        )

    async def rider_pickup(
        self,
        principal: Principal,
        order_id: str,
        *,
        code: str | None = None,
        tapped_at: datetime | None = None,
    ) -> Order:
        order = await self.rider_order(principal, order_id, claims="collected")
        if order.picked_up_at is not None:
            return order  # the answer to their first tap was lost
        cfg = (await self.limits.get()).riders

        def may(o: Order) -> None:
            _rider_check(o, principal.uid)
            _not_over(o)
            if open_changes(o):
                raise NotReady(
                    "Something is sold out, and the shop is waiting for the customer's answer. Please wait a moment."
                )
            if cfg.pickup_needs_ready and needs_ready(o) and o.ready_at is None:
                raise NotReady("The shop has not marked this order ready yet. Ask them to press Ready.")

        async with self._unless_stopped(principal, order_id, "collected"):
            may(order)
            if cfg.pickup_code and needs_ready(order):
                if not code:  # not a wrong one: it does not use up a try
                    raise CodeNeeded("Ask the shop for the pickup code of this order.")
                await self.verify_code(order_id, "pickup_code", code, ask="Ask the shop to read it out again")
            now = utcnow()
            return await self._collected(
                order,
                _when(tapped_at, _latest(order.ready_at, order.rider_assigned_at), now),
                now,
                actor_type=A.RIDER,
                actor_id=principal.uid,
                check=may,
            )

    async def _collected(self, order: Order, at: datetime, now: datetime, **step: Any) -> Order:
        """The rider has it. The customer hears when it arrives, so that is worked out first."""
        changes: dict[str, Any] = {"picked_up_at": at, **_there_by("arrived_at_shop_at", order, at)}
        arrives, others = await self.arrivals.after(order, {**changes, "status": S.PICKED_UP}, now)
        if arrives is not None:
            changes["estimated_delivery_at"] = arrives
            changes["told_delivery_at"] = arrives
        order = await self.transition(order.id, S.PICKED_UP, patch=changes, **step)
        if arrives is not None:
            for other in others:  # the same news is about them: they come together
                await self.repos.orders.update(
                    other.id, {"estimated_delivery_at": arrives, "told_delivery_at": arrives}
                )
        return order

    async def rider_in_transit(self, principal: Principal, order_id: str) -> Order:
        order = await self.rider_order(principal, order_id, claims="collected")
        if order.status == S.IN_TRANSIT or order.delivered_at is not None:
            return order

        def may(o: Order) -> None:
            _rider_check(o, principal.uid)
            _not_over(o)

        async with self._unless_stopped(principal, order_id, "collected"):
            return await self.transition(
                order_id, S.IN_TRANSIT, actor_type=A.RIDER, actor_id=principal.uid, check=may
            )

    async def rider_deliver(
        self, principal: Principal, order_id: str, code: str, *, tapped_at: datetime | None = None
    ) -> Order:
        order = await self.rider_order(principal, order_id, claims="delivered")
        if order.leg_kind == "first_mile":
            raise InvalidTransition("Hand the package to the hub staff; they confirm it in the hub console")
        if order.delivered_at is not None:
            return order  # the answer to their first tap was lost
        now = utcnow()

        def called_back(o: Order) -> bool:
            """Its waybill was stopped before the rider came to the door. (A phone without a connection says so later.)"""
            return o.recalled_at is not None and _when(tapped_at, o.picked_up_at, now) >= o.recalled_at

        def may(o: Order) -> None:
            _rider_check(o, principal.uid)
            _not_over(o, "delivered")
            if called_back(o):
                raise OrderStopped(f"{TO_THE_HUB}. If they have it already, our team will call you")

        if stopped(order) is None:
            _expect(order, {S.PICKED_UP, S.IN_TRANSIT})
        # A trip's orders share one delivery code: wrong guesses count against all of them, or each extra order
        # of the cart would give the rider more tries at the same code.
        linked = [o.id for o in await self.trip_orders(order) if o.id != order.id]
        ask = ASK_RECIPIENT if order.parcel is not None else ASK_CUSTOMER
        try:  # with the right code they were at the door, also when the order was stopped meanwhile
            await self.verify_code(order_id, "delivery_code", code, linked=linked, ask=ask)
        except IncorrectCode:
            if called_back(order):
                raise InvalidTransition(TO_THE_HUB) from None
            raise

        def brought(o: Order) -> dict[str, Any]:
            at = _when(tapped_at, o.picked_up_at, utcnow())
            return {"delivered_at": at, **_there_by("arrived_at_door_at", o, at)}

        async with self._unless_stopped(principal, order_id, "delivered"):
            may(order)
            done = await self.transition(
                order_id,
                S.DELIVERED,
                actor_type=A.RIDER,
                actor_id=principal.uid,
                patch=brought,
                check=may,
            )
        if done.recalled_at is not None:  # they had it before the waybill was stopped
            await self._rider_says(order_id, principal.uid, "delivered")
        return done

    async def verify_code(
        self,
        order_id: str,
        field: Literal["delivery_code", "pickup_code"],
        code: str,
        *,
        ask: str,
        linked: Sequence[str] = (),
        called: str | None = None,
    ) -> None:
        """Check a confirmation code; too many wrong tries lock it, and only it: tries at the shop's counter don't count at
        the customer's door. `linked` orders (the rest of a trip) that have the same code share its tries and its lock.
        `ask` is what to do about a wrong one, `called` what the page calls this code."""
        path = self.repos.codes_path(order_id)
        max_attempts = self.code_max_attempts
        tries, lock = (
            ("attempts", "locked") if field == "delivery_code" else ("pickup_attempts", "pickup_locked")
        )

        async def fn(tx: Transaction) -> str:
            doc = await tx.get(path)
            expected = str((doc or {}).get(field) or "")
            if doc is None or not expected:
                return "missing"
            others: dict[str, dict[str, Any]] = {}
            for oid in linked:
                other_path = self.repos.codes_path(oid)
                other = await tx.get(other_path)
                if other and str(other.get(field) or "") == expected:
                    others[other_path] = other
            if doc.get(lock) or any(o.get(lock) for o in others.values()):
                return "locked"
            if same_code(expected, code):
                for p in (path, *others):
                    tx.update(p, {tries: 0})
                return "ok"
            attempts = max(int(d.get(tries, 0)) for d in (doc, *others.values())) + 1
            for p in (path, *others):
                tx.update(p, {tries: attempts, lock: attempts >= max_attempts})
            return "wrong"

        outcome = await self.repos.store.run_transaction(fn)
        if outcome == "ok":
            return
        if outcome == "locked":
            raise PermissionDenied("Too many incorrect codes. Please contact support.")
        if outcome == "missing":
            raise InvalidTransition("This order has no confirmation code")
        kind = called or ("pickup" if field == "pickup_code" else "delivery")
        raise IncorrectCode(f"This is not the {kind} code. {ask}.")

    async def complete_after_delivery(self, payload: dict[str, Any]) -> None:
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order is None or order.status != S.DELIVERED:
            return
        await self.transition(
            order.id,
            S.COMPLETED,
            actor_type=A.SYSTEM,
            actor_id="system",
            patch=await self._completed(utcnow()),
        )

    # ============================================================================ staff flows
    async def intervene(
        self,
        principal: Principal,
        order_id: str,
        to: OrderStatus,
        reason: str,
        refund_amount_kobo: int | None = None,
        liability: Liability | None = None,
        confirmation: Confirmation | None = None,
        *,
        reason_code: ReasonCode | None = None,
        lines: Sequence[RefundLine] = (),
    ) -> Order:
        """The team takes a step for somebody else. Only the steps of `staff_moves`, always with a reason, always on
        record; an order is only delivered when somebody confirmed that it arrived."""
        require(principal, Permission.ORDERS_INTERVENE)
        order = await self.get(order_id)
        move = next((m for m in staff_moves(order) if m.to == to), None)
        if move is None:
            if await self._did_so(principal, order, to, reason):
                return order
            why = no_refund_now(order) if to == S.REFUND_PENDING else None
            raise InvalidTransition(why or f"This is not possible now: the order is {SO_FAR[order.status]}")
        if to == S.RESTAURANT_ACCEPTED:
            shop = await self.repos.restaurants.get(order.restaurant_id)
            return await self.accept(
                principal, order_id, shop.expected_prep_minutes if shop else 30, reason=reason
            )
        metadata: dict[str, Any] = {"intervention": True}
        patch: dict[str, Any] = {}
        now = utcnow()
        if move.needs_confirmation:
            metadata["confirmation"] = await self._confirmed(order, confirmation)
        refund: Callable[[Order], dict[str, Any]] | None = None
        if to == S.REFUND_PENDING:
            refund = await self.refund_by_team(
                principal,
                order,
                reason_code=reason_code,
                amount_kobo=refund_amount_kobo,
                liability=liability,
                lines=lines,
            )
            if order.completed_at is None:
                patch = off("staff", reason)
        elif to == S.CANCELLED:
            patch = off("staff", reason)
        elif to == S.COMPLETED:
            if order.completed_at is None:
                patch = await self._completed(now)
            if order.status == S.READY_FOR_PICKUP:
                patch["picked_up_at"] = now
        elif to == S.DELIVERED:
            patch = {"delivered_at": now}

        def facts(o: Order) -> dict[str, Any]:
            if refund is not None:
                metadata.update(refund(o))
            return dict(metadata)

        step: dict[str, Any] = {
            "actor_type": A.STAFF,
            "actor_id": principal.uid,
            "reason": reason,
            "metadata": facts,
        }
        before = order.status
        if to == S.READY_FOR_PICKUP:
            order = await self.mark_ready(principal, order_id, reason=reason)
        elif to == S.PREPARING:
            order = await self.mark_preparing(principal, order_id, reason=reason)
        elif to == S.PICKED_UP:
            order = await self._collected(order, now, now, **step)
        else:
            order = await self.transition(order_id, to, patch=patch, **step)
        await self.for_the_shop(
            principal,
            order,
            "moved",
            reason,
            **{"from": before.value, "to": to.value},
            **{
                k: v
                for k, v in metadata.items()
                if k in ("confirmation", "refund_amount_kobo", "refund_liability", "refund_reason_code")
            },
        )
        return order

    async def _confirmed(self, order: Order, how: Confirmation | None) -> dict[str, Any]:
        """How the team knows that the customer has it: their code, or what was asked and answered."""
        if how is None:
            raise ValidationFailed(
                "Say how you know that the customer has the order: their code, or a call to them",
                details={"field": "confirmation"},
            )
        if how.kind == "code":
            field: Literal["delivery_code", "pickup_code"] = (
                "pickup_code" if order.fulfillment == Fulfillment.PICKUP else "delivery_code"
            )
            await self.verify_code(order.id, field, how.code or "", ask=ASK_CUSTOMER)
            return {"kind": "code"}
        if len((how.note or "").strip()) < 5:
            raise ValidationFailed(
                "Write down what the customer said, or what the photo shows",
                details={"field": "confirmation.note"},
            )
        return {"kind": how.kind, "note": (how.note or "").strip()[:500]}

    async def finish_what_stopped(self, older_than: timedelta = timedelta(minutes=5)) -> dict[str, int]:
        """Orders whose next step was lost on the way (a timer or an event that never came): the sweep job takes it for
        them. Safe to repeat.

        - a shop's time to answer is over, and nothing happened;
        - an order was delivered and is not completed (its rider is not free, nobody is paid);
        - an order was not paid in time and is still open (a group's too: whoever paid their share gets it back)."""
        now = utcnow()
        done = {"answers": 0, "deliveries": 0, "unpaid": 0}
        waiting = await self.repos.orders.find(
            where=[("status", "==", S.SUBMITTED_TO_RESTAURANT.value)], limit=500
        )
        for order in waiting:
            if order.accept_by is not None and order.accept_by < now - timedelta(minutes=2):
                done["answers"] += await self._try(self.restaurant_timeout, order)
        arrived = await self.repos.orders.find(where=[("status", "==", S.DELIVERED.value)], limit=500)
        for order in arrived:
            if order.updated_at > now - older_than:
                continue
            event = await self.last_step(order.id, S.DELIVERED)
            if event is not None:
                await self.emitter.emit("order.delivered", _event_payload(order, event.from_status, event))
                done["deliveries"] += 1
        unpaid = await self.repos.orders.find(
            where=[
                ("status", "in", [S.DRAFT.value, S.PENDING_PAYMENT.value]),
                ("created_at", "<", now - timedelta(seconds=self.unpaid_ttl) - older_than),
            ],
            order_by=[("created_at", "desc")],
            limit=200,
        )
        until = time.monotonic() + UNPAID_ROUND
        for order in unpaid:
            if order.is_leg:  # a rider job of a waybill starts without a payment
                continue
            if time.monotonic() > until:
                break
            done["unpaid"] += await self._try(self.expire_unpaid, order)
        return done

    @staticmethod
    async def _try(step: Callable[[dict[str, Any]], Any], order: Order) -> int:
        """One step for one order. What goes wrong with it must not keep the others waiting."""
        try:
            await step({"order_id": order.id})
            return 1
        except InvalidTransition:  # its own timer, or a person, was a moment faster
            logger.info("order already moved on", extra={"extra_fields": {"order_id": order.id}})
        except Exception:
            logger.exception("order not moved on", extra={"extra_fields": {"order_id": order.id}})
        return 0

    async def unsettled_completed(self, older_than: timedelta = timedelta(minutes=5)) -> list[Order]:
        """Completed orders the ledger has not settled yet (their `order.completed` event was lost or failed)."""
        cutoff = utcnow() - older_than
        orders = await self.repos.orders.find(
            where=[
                ("status", "in", [S.COMPLETED.value, S.PARTIALLY_REFUNDED.value]),
                ("settled_at", "==", None),
            ],
            limit=500,
        )
        return [o for o in orders if o.completed_at and o.completed_at < cutoff]

    async def refunds_stuck(self, older_than: timedelta) -> list[Order]:
        """Orders that have waited this long for a refund that is not on record, or that is over: the sweep tries to go on
        with them every few minutes, in vain."""
        waiting = await self.repos.orders.find(where=[("status", "==", S.REFUND_PENDING.value)], limit=500)
        cutoff, stuck = utcnow() - older_than, []
        for order in waiting:
            if order.updated_at >= cutoff:
                continue
            try:
                _, on_record = await self._refund_asked(order)
                goes_on = on_record and (await self.payments.gone_back(order)).under_way
            except Exception:  # what is in its way is in the way of this look too
                logger.exception("refund not looked at", extra={"extra_fields": {"order_id": order.id}})
                goes_on = False
            if not goes_on:
                stuck.append(order)
        return stuck

    async def _maybe_paid_in_vain(self, cutoff: datetime, also: Iterable[str]) -> dict[str, Order]:
        """Orders whose money may have to go back: called off or paid twice in the last days, paid in these days although they
        are older (a transfer can take long), and `also`, however old those are."""
        since = utcnow() - REPAIR_WINDOW
        cancelled = await self.repos.orders.find(
            where=[("status", "==", S.CANCELLED.value), ("created_at", ">=", since)],
            order_by=[("created_at", "desc")],
            limit=500,
        )
        others = {
            *also,
            *await self.payments.orders_paid_late(since),
            *await self.payments.orders_paid_twice(since, cutoff),
        }
        return {o.id: o for o in cancelled} | await self.repos.orders.get_many(sorted(others))

    async def money_left(
        self, older_than: timedelta, also: Iterable[str]
    ) -> list[tuple[Order, int, datetime]]:
        """Money that no order needs and that nobody has given back in this time, by order: paid for one that was called
        off, or a second time for the same one. `also`: orders to look at however long ago they were made."""
        cutoff = utcnow() - older_than
        orders = await self._maybe_paid_in_vain(cutoff, also)
        left: dict[str, tuple[Order, int, datetime]] = {}
        for p in await self.payments.unrefunded_payments(list(orders)):
            order = orders[p["order_id"]]
            since = max(p["updated_at"], order.updated_at) if order.status == S.CANCELLED else p["updated_at"]
            if since < cutoff and _paid_in_vain(order, p):
                kobo, first = left[order.id][1:] if order.id in left else (0, since)
                left[order.id] = (order, kobo + p["amount_kobo"] - p["refunded_kobo"], min(first, since))
        return list(left.values())

    async def settle_overdue(self, older_than: timedelta = timedelta(minutes=5)) -> int:
        """The sweep: shops and riders get their money for completed orders that were left out, and everybody else who
        waits for that news gets it too."""
        settled = 0
        for order in await self.unsettled_completed(older_than):
            try:
                if not await self.payments.settle_completed_order(order):
                    continue
                settled += 1
                event = await self.last_step(order.id, S.COMPLETED)
                if event is not None:
                    await self.emitter.emit(
                        "order.completed",
                        _event_payload(order, event.from_status, event) | {"to": S.COMPLETED.value},
                    )
            except Exception:
                logger.exception("order not settled", extra={"extra_fields": {"order_id": order.id}})
        return settled

    async def repair_lost_events(
        self, older_than: timedelta = timedelta(minutes=5), also: Iterable[str] = ()
    ) -> dict[str, int]:
        """Order events are published after the order is saved; one that is lost would leave money stuck. The
        sweep job calls this (safe to repeat: the refund paths are idempotent):

        - an order waiting for a refund that is not on record, or only in part, gets its refund event again;
        - one whose refund is over, but which was not told so, goes on;
        - a group whose order is cancelled, and that does not know it, hears of it and gets its shares back;
        - money paid for an order that is cancelled, with no refund on record, is refunded like any payment
          that arrives after a cancellation;
        - so is the second payment of an order that was paid twice.

        `also`: orders whose money could not be given back so far. It is tried again however long ago they were made."""
        cutoff = utcnow() - older_than
        waiting = await self.repos.orders.find(where=[("status", "==", S.REFUND_PENDING.value)], limit=500)
        waiting = [o for o in waiting if o.updated_at < cutoff]
        restarted = finished = 0
        for order in waiting:
            event, on_record = await self._refund_asked(order)
            if event is not None and not on_record:
                await self.emitter.emit(
                    "order.refund_pending", _event_payload(order, event.from_status, event)
                )
                restarted += 1
                continue
            try:
                finished += await self.refunds_over(order.id)
            except Exception:
                logger.exception("order not moved on", extra={"extra_fields": {"order_id": order.id}})
        orders = {
            o.id: o
            for o in (await self._maybe_paid_in_vain(cutoff, also)).values()
            if o.status != S.CANCELLED or o.updated_at < cutoff
        }
        groups = await self.repos.group_orders.get_many(
            sorted(
                {o.group_order_id for o in orders.values() if o.status == S.CANCELLED and o.group_order_id}
            )
        )
        for group in groups.values():
            order = orders.get(group.order_id or "")
            if order is None or order.status != S.CANCELLED or group.status == "cancelled":
                continue
            event = await self.last_step(order.id, S.CANCELLED)
            if event is not None:
                del orders[
                    order.id
                ]  # its shares go back with this news; the next sweep sees whether they did
                await self.emitter.emit("order.cancelled", _event_payload(order, event.from_status, event))
        held = [
            p
            for p in await self.payments.unrefunded_payments(list(orders))
            if _paid_in_vain(orders[p["order_id"]], p)
        ]
        for payment in held:
            await self.emitter.emit(
                "payment.orphaned",
                {
                    "order_id": payment["order_id"],
                    "payment_id": payment["id"],
                    **_whole_payment(
                        orders[payment["order_id"]], payment["amount_kobo"] - payment["refunded_kobo"]
                    ),
                },
            )
        return {
            "refunds_restarted": restarted,
            "refunds_finished": finished,
            "late_payments_refunded": len(held),
        }


def refund_meta(plan: RefundPlan, stage: str, *, asked_by: str | None = None) -> dict[str, Any]:
    """A refund as the event says it. `asked_by`: the member of the team who wants it; finance has to agree then."""
    return {
        "refund_amount_kobo": plan.amount_kobo,
        "refund_reason_code": plan.reason_code,
        "refund_parts": dict(plan.parts),
        "refund_lines": [line.model_dump() for line in plan.lines],
        "refund_liability": plan.liability,
        "refund_stage": stage,
        "refund_auto_approve": plan.auto and asked_by is None,
        "refund_shop_kobo": plan.shop_kobo,
        "refund_rider_kobo": plan.rider_kobo,
        **({"refund_asked_by": asked_by} if asked_by else {}),
    }


def _paid_in_vain(order: Order, payment: dict[str, Any]) -> bool:
    """Money for an order that was called off, or a second payment for one. An order that has not heard yet that it is paid
    keeps the first payment it hears of: which one, nobody knows now."""
    if order.status == S.CANCELLED:
        return True
    if order.payment.provider == "group":
        return False  # each friend paid a share; one that nobody needs went back at once (GroupOrderService)
    return order.status not in NOT_PAID and order.payment.reference not in (None, payment["reference"])


def _whole_payment(order: Order, amount_kobo: int) -> dict[str, Any]:
    """A payment that no order needs: it came after the order was cancelled, or the order was paid already."""
    late = order.status == S.CANCELLED
    return refund_meta(
        RefundPlan(
            reason_code="late_payment" if late else "duplicate_payment",
            amount_kobo=amount_kobo,
            liability="platform",
            auto=True,
        ),
        "before_completion",
    )


def why_it_ends(order: Order) -> ReasonCode:
    """The team refunds an order without saying why: how far it had come says most of it."""
    if order.completed_at is not None:
        return "other"
    if order.picked_up_at is not None or order.delivered_at is not None:
        return "not_delivered"
    if order.is_parcel or order.is_waybill:  # it is ready as soon as it is paid
        return "customer_cancelled" if order.arrived_at_shop_at is None else "cancelled_after_preparation"
    if order.ready_at is not None:
        return "cancelled_after_preparation"
    return "customer_cancelled" if order.accepted_at is None else "cancelled_after_accept"


def off(by: Literal["customer", "restaurant", "rider", "system", "staff"], reason: str) -> dict[str, Any]:
    """Fields of an order that is called off now."""
    return {"cancelled_at": utcnow(), "cancelled_by": by, "cancellation_reason": reason}


def _after_payment(order: Order, now: datetime) -> dict[str, Any]:
    """The arrival was worked out when the order was placed, and the shop only gets it now."""
    if order.estimated_delivery_at is None or order.scheduled_for is not None or order.is_waybill:
        return {}
    return {"estimated_delivery_at": order.estimated_delivery_at + (now - order.created_at)}


def _when(tapped: datetime | None, after: datetime | None, now: datetime) -> datetime:
    """When a rider did something: when they tapped, if that can be (their phone had no network), else now."""
    if tapped is None or not now - TAPS_COUNT_FOR <= tapped <= now:
        return now
    return tapped if after is None or tapped >= after else now


def _latest(*times: datetime | None) -> datetime | None:
    return max((t for t in times if t is not None), default=None)


def _there_by(
    field: Literal["arrived_at_shop_at", "arrived_at_door_at"], order: Order, at: datetime
) -> dict[str, Any]:
    """Their arrival was noted later than what they did there, which their phone could not send at once."""
    came: datetime | None = getattr(order, field)
    return {field: at} if came is not None and came > at else {}


def stopped(order: Order) -> str | None:
    """How an order stands that nobody should go on with; None for the others."""
    if order.status == S.DISPUTED:
        return "is under review"
    off_now = called_off(order) or order.status in (S.CANCELLED, S.REFUND_PENDING, S.REFUNDED)
    return "was called off" if off_now else None


def _not_over(order: Order, claims: Claim = "collected") -> None:
    """A rider goes on with an order that was stopped before we heard of it. What they have with them they keep: the team
    calls them (`OrderStopped`)."""
    if stopped(order) is None:
        return
    why = (
        "Our team stopped this order and is looking into it"
        if order.status == S.DISPUTED
        else "This order was called off"
    )
    if claims == "delivered":  # the code is right: the customer has it, or is about to get it
        raise OrderStopped(
            f"{why}. Your code is right, and our team will call you. If you still have the order with you, keep it"
        )
    raise OrderStopped(f"{why}. If you have it with you, keep it: our team will call you")


def _known_ready(order: Order) -> bool:
    """It was ready before this rider took it: the offer said so."""
    ready, taken = order.ready_at, order.rider_assigned_at
    return ready is not None and taken is not None and ready < taken


def _expect(order: Order, allowed: set[OrderStatus]) -> None:
    if order.status not in allowed:
        raise InvalidTransition(f"This is not possible now: the order is {SO_FAR[order.status]}")


def _step_to(status: OrderStatus, events: Sequence[OrderEvent]) -> OrderEvent | None:
    """The last step to this status. A line about something that happened while the order had it is no step."""
    return next((e for e in reversed(events) if e.to_status == status != e.from_status), None)


def _event_payload(order: Order, previous: OrderStatus | None, event: OrderEvent) -> dict[str, Any]:
    return {
        "order_id": order.id,
        "from": previous.value if previous else None,
        "to": order.status.value,
        "event_id": event.id,
        "metadata": {**event.metadata, "reason": event.reason},
        "fulfillment": order.fulfillment.value,
        "actor_type": event.actor_type.value,
        "actor_id": event.actor_id,
    }


def _worth_more(order: Order) -> tuple[Way, ...]:
    """Somebody who waits for food that is not coming has to know; who has it gets the way to the receipt."""
    if order.status == S.REFUND_PENDING and called_off(order) and cancelled_by(order) != "customer":
        return Way.SMS, Way.EMAIL
    return (Way.EMAIL,) if order.status == S.DELIVERED else ()


def _frees_voucher(order: Order, to: OrderStatus, event: OrderEvent) -> bool:
    """An order that comes to nothing gives its voucher back: cancelled (nothing was paid for it), or called off before it
    was ever completed. Then all that was paid goes back, and that can take days: the voucher does not wait for it, unless
    finance has to agree to the refund first."""
    if to == S.REFUND_PENDING:
        return order.completed_at is None and event.metadata.get("refund_auto_approve") is True
    return to == S.CANCELLED or (to == S.REFUNDED and order.completed_at is None)


def _money_guard(order: Order, to: OrderStatus) -> None:
    """Keep order status consistent with money: an order holding customer money is refunded, never just cancelled."""
    # A waybill's rider jobs hold none: they are paid through their waybill.
    if to == S.CANCELLED and order.status not in (S.DRAFT, S.PENDING_PAYMENT) and not order.is_leg:
        raise InvalidTransition("This order has been paid, so it must be refunded rather than cancelled")
    if to == S.REFUND_PENDING and order.is_leg:
        raise InvalidTransition("This rider job is paid through its waybill; cancel it instead")
    if order.status == S.REFUND_PENDING and to == S.COMPLETED and order.completed_at is None:
        # Completing settles the order (the shop and the rider are credited) while its refund still pays out.
        raise InvalidTransition(
            "This order was never completed, so it cannot be marked completed while it is being refunded"
        )


def _flow_guard(order: Order, to: OrderStatus, actor: ActorType) -> None:
    """Transitions that exist only for interstate waybills and their internal rider jobs."""
    if order.status == S.PAID and to == S.IN_TRANSIT and not order.is_waybill:
        raise InvalidTransition("Only waybills go in transit straight from payment")
    if order.status == S.DRAFT and to == S.READY_FOR_PICKUP and not order.is_leg:
        raise InvalidTransition("Only waybill rider jobs skip payment")
    if to == S.DELIVERED and actor == A.SYSTEM and not order.is_waybill:
        raise InvalidTransition("Only waybills are marked delivered by the system")
    if to == S.SUBMITTED_TO_RESTAURANT and order.vertical in (Vertical.PARCEL, Vertical.WAYBILL):
        raise InvalidTransition("Packages are not sent to a merchant")


def _change_guard(order: Order, to: OrderStatus, actor: ActorType) -> None:
    """Something is sold out, and the customer is choosing what happens (services/changes.py): nothing leaves the shop
    before they did. Only then can the server end an order the shop works on, or the customer one with a rider."""
    waiting = open_changes(order)
    if waiting and to in (S.READY_FOR_PICKUP, S.PICKED_UP):
        raise InvalidTransition(
            f"{waiting[0].name} is sold out, and the customer has not chosen yet what to do about it",
            details={"change_id": waiting[0].id},
        )
    if to == S.REFUND_PENDING and not waiting:
        if actor == A.SYSTEM and order.status in COOKING:
            raise InvalidTransition("The shop is working on this order")
        if actor == A.CUSTOMER and order.status == S.RIDER_ASSIGNED:
            raise InvalidTransition(
                "This order can no longer be cancelled in the app; please contact support"
            )


def _rider_check(order: Order, uid: str) -> None:
    if order.rider_id != uid:
        raise PermissionDenied("This delivery is assigned to another rider")


__all__ = ["ACTIVE_FULFILMENT", "Confirmation", "OrderService", "off", "why_it_ends"]
