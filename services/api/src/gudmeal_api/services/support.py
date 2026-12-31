"""What people ask our team (docs/adr/0042-support-requests.md; the rules are in domain/support.py).

Customers, riders and shops open a request, write more, add photos, pass it on when it takes too long, say when it is not
solved, and rate how it went. Our team answers, writes notes for each other, takes requests on and gives money back. A shop
says what happened with an order it is about. Every change is one transaction, so two people never undo each other's."""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from itertools import batched
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..domain.geo import GeoPoint
from ..domain.models import (
    REQUESTS,
    Order,
    OrderEvent,
    Requester,
    ShopResponse,
    SupportTicket,
    TicketCategory,
    TicketLine,
    TicketMessage,
    TicketPhoto,
)
from ..domain.money import format_naira
from ..domain.notices import Notice
from ..domain.operations import Priority, SupportTargets
from ..domain.order_rules import no_refund_now
from ..domain.order_state import ActorType, OrderStatus
from ..domain.refunds import FROM_CATEGORY, OTHER_PAYMENT, Liability, ReasonCode, RefundLine
from ..domain.support import (
    ACTIVE,
    CLOSE_ACCOUNT,
    EMERGENCY,
    ENDED,
    IN_WORDS,
    STATUS_IN_WORDS,
    answer_text,
    by_urgency,
    can_do,
    figures,
    is_active,
    is_complaint,
    is_overdue,
    label,
    more_urgent,
    own_view,
    priority_of,
    reference_of,
    said,
    shop_view,
    still_missing,
    team_view,
    waiting_since,
)
from ..domain.watch import MONEY_RULES
from ..domain.wording import REFUND_STEP, back_to, refund_text
from ..errors import Conflict, InvalidTransition, NotFound, PermissionDenied, ValidationFailed
from ..ledger.audit import AuditLog
from ..logging_setup import log_event
from ..repositories import Repositories, Transaction, to_doc
from ..security.rbac import Permission, Principal, require, require_restaurant
from .files import EXTENSIONS, FileStore, check_upload, read_upload
from .infra import IdentityAdmin
from .limits import OperationsLimits
from .notices import Notifier
from .orders import OrderService, off, short_code, unused_code
from .payments import ENDED_REFUNDS, PaymentService

logger = logging.getLogger(__name__)

PHOTOS = {"image/jpeg", "image/png", "image/webp"}
MESSAGES_PER_TICKET = 100
#: The same words about the same order again within this time: the phone sent them twice.
SENT_TWICE = timedelta(minutes=10)
#: How many are read for one page of the list; the newest (or those waiting longest) come first.
READ_AT_ONCE = 1000
SHOWN_AT_ONCE = 200

#: Why a customer reports one of Yummy's answers, as the team reads it.
ANSWER_REASONS = {
    "offensive": "it is offensive or unsafe",
    "wrong": "it is wrong",
    "other": "something else is wrong with it",
}
_LOOK_AGAIN = "If something is still wrong, open your request and tell us: we look at it again."
# What whoever asked is told when the team moves their ticket on (on their pages it is a "request"): title, and the text
# when nobody wrote one.
TICKET_NEWS = {
    "in_progress": ("We're looking into your request", "Our team is working on it and will answer here."),
    "escalated": ("We're looking into your request", "A senior member of our team has your request now."),
    "resolved": ("Your request is solved", _LOOK_AGAIN),
    "closed": ("Your request is closed", _LOOK_AGAIN),
}
#: To whoever says that an order never came, when our team decides about it on the order's page.
MONEY_ASKED_FOR = "We looked into this and asked for your money back. The refund is checked once more, and we tell you when it is on its way."
COUNTS_AS_DONE = f"We looked into this, and your order counts as completed. {_LOOK_AGAIN}"
ANSWERED = "We answered your request"
RECEIVED = "We have your request"
#: Orders whose refund was asked for and not refused.
MONEY_BACK = (OrderStatus.REFUND_PENDING, OrderStatus.REFUNDED, OrderStatus.PARTIALLY_REFUNDED)
#: Instead of what somebody wrote before they deleted their account.
GONE = "(removed with the account)"


def utcnow() -> datetime:
    return datetime.now(UTC)


class TicketInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    category: TicketCategory
    description: str = Field(default="", max_length=2000)
    order_id: str | None = Field(default=None, max_length=64)
    lines: list[RefundLine] = Field(
        default_factory=list, max_length=50
    )  # the things of the order it is about
    missing_item_ids: list[str] = Field(default_factory=list, max_length=20)  # the same from older apps
    payment_reference: str | None = Field(default=None, max_length=120)
    #: Who asks. Left out, it is the customer, or whatever the person is to the order.
    role: Literal["customer", "rider", "shop"] | None = None
    restaurant_id: str | None = Field(default=None, max_length=64)  # the shop that asks
    channel: Literal["app", "web", "ai_agent", "whatsapp"] = "app"

    @field_validator("category")
    @classmethod
    def _a_request(cls, value: str) -> str:
        if value not in REQUESTS:
            raise ValueError("Choose what your request is about")
        return value

    @model_validator(mode="after")
    def _says_something(self) -> TicketInput:
        if len(self.description) < 5 and not (self.lines or self.missing_item_ids):
            raise ValueError("Tell us what happened in a few words")
        if (self.lines or self.missing_item_ids) and not self.order_id:
            raise ValueError("Missing items require an order")
        return self


class TicketText(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=2000)


class TicketReason(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(default="", max_length=1000)


class TicketRating(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    stars: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)


class AnswerReport(BaseModel):
    """A customer flags something Yummy, the AI assistant, wrote, from the chat itself. Google Play asks every app with
    AI answers for a way to report an offensive one without leaving the app."""

    model_config = ConfigDict(str_strip_whitespace=True)
    reason: Literal["offensive", "wrong", "other"]
    answer: str = Field(min_length=1, max_length=20_000)
    question: str = Field(default="", max_length=20_000)  # what the customer had asked, if anything
    channel: Literal["app", "web"] = "app"


class TicketUpdate(BaseModel):
    """What our team does with a request. Whatever is left out stays as it is."""

    model_config = ConfigDict(str_strip_whitespace=True)
    status: Literal["open", "in_progress", "escalated", "resolved", "closed"] | None = None
    resolution: str | None = Field(default=None, max_length=2000)  # an answer: whoever asked reads it
    note: str | None = Field(default=None, max_length=2000)  # only our team reads it
    assigned_to: str | None = Field(default=None, max_length=128)  # "me", somebody of our team, or null
    priority: Priority | None = None
    category: TicketCategory | None = None
    refund_amount_kobo: int | None = Field(default=None, gt=0)
    # Without one, the rule for the reason says who bears it.
    refund_liability: Liability | None = None
    reason_code: ReasonCode | None = None
    lines: list[RefundLine] = Field(default_factory=list, max_length=50)

    @field_validator("category")
    @classmethod
    def _a_request(cls, value: str | None) -> str | None:
        if value is not None and value not in REQUESTS:
            raise ValueError("Choose what the request is about")
        return value


#: Says what changes on a request as it is now. Can be asked twice, so it does nothing else.
Change = Callable[[SupportTicket, datetime], dict[str, Any]]


class SupportService:
    def __init__(
        self,
        repos: Repositories,
        orders: OrderService,
        payments: PaymentService,
        audit: AuditLog,
        notifier: Notifier,
        limits: OperationsLimits,
        files: FileStore,
        identity: IdentityAdmin,
    ) -> None:
        self.repos = repos
        self.orders = orders
        self.payments = payments
        self.audit = audit
        self.notifier = notifier
        self.limits = limits
        self.files = files
        self.identity = identity

    # ============================================================================ whoever asks
    async def open(self, principal: Principal, data: TicketInput) -> dict[str, Any]:
        order = await self.orders.get_for(principal, data.order_id) if data.order_id else None
        role = _role(principal, order, data)
        lines = _things(order, data)
        if data.payment_reference and not await self.payments.is_payer(principal.uid, data.payment_reference):
            raise NotFound("We can't find that payment on your account")
        now = utcnow()
        text = data.description or f"{IN_WORDS[data.category]}: {_named(lines)}"
        shop_id = data.restaurant_id if role == "shop" else None
        if order is not None and not order.is_parcel and not order.is_waybill:
            shop_id = order.restaurant_id
        shop = await self.repos.restaurants.get(shop_id) if shop_id else None
        asked = _new(
            principal.uid,
            now,
            role=role,
            name=await self._name(principal, role),
            order=order,
            restaurant_id=shop_id,
            restaurant_name=shop.name if shop else (order.restaurant_name if order and shop_id else None),
            category=data.category,
            description=text,
            lines=lines,
            missing_item_ids=data.missing_item_ids,
            payment_reference=data.payment_reference,
            channel=data.channel,
            priority=priority_of(data.category),
        )
        ticket = await self._keep(asked)
        if shop_id and is_complaint(ticket):
            await self.notifier.notify_restaurant(
                shop_id,
                "A customer reported a problem",
                f"Order {ticket.order_code}: {label(ticket)}{f' ({_named(lines)})' if lines else ''}. "
                "Tell us what happened under Complaints.",
                {"ticket_id": ticket.id, "order_id": ticket.order_id or ""},
                once=f"complaint:{ticket.id}",
            )
        await self._confirm(ticket)
        return await self._own_view(ticket)

    async def report_answer(self, principal: Principal, data: AnswerReport) -> dict[str, Any]:
        """One of Yummy's answers for a person to look at, with the question it answered."""

        def clip(text: str, most: int) -> str:
            text = " ".join(text.split())
            return text if len(text) <= most else f"{text[: most - 1]}…"

        asked = f"The customer asked: “{clip(data.question, 500)}”\n" if data.question else ""
        ticket = _new(
            principal.uid,
            utcnow(),
            role="customer",
            name=await self._name(principal, "customer"),
            category="ai_answer",
            description=f"Yummy's answer was reported: {ANSWER_REASONS[data.reason]}.\n{asked}"
            f"Yummy wrote: “{clip(data.answer, 1200)}”",
            channel=data.channel,
            priority="high" if data.reason == "offensive" else "normal",
        )
        return await self._own_view(await self._keep(ticket))

    async def request_closure(self, principal: Principal) -> dict[str, Any]:
        """A rider, a shop or someone on the team asks for their account to be closed. They cannot delete it themselves:
        earnings, payouts and KYC files have to be settled first (ADR-0035). Asking twice makes one ticket."""
        uid = principal.uid
        mine = await self.repos.tickets.find(
            where=[("opened_by", "==", uid), ("category", "==", "account")], limit=50
        )
        asked = next((t for t in mine if is_active(t) and t.description.startswith(CLOSE_ACCOUNT)), None)
        if asked is None:
            rider = await self.repos.riders.get(uid)
            work = [
                *(["rider"] if rider is not None or principal.is_rider else []),
                *(["shop"] if principal.restaurant_roles else []),
                *(["team"] if principal.is_staff else []),
            ]
            name = (rider.name if rider else None) or principal.name or "Someone"
            reach = [rider.phone if rider else None, principal.phone, principal.email]
            contact = ", ".join(dict.fromkeys(c for c in reach if c)) or "no phone or email on the account"
            asked = _new(
                uid,
                utcnow(),
                role="rider" if "rider" in work else "shop" if "shop" in work else "customer",
                name=name,
                category="account",
                description=f"{CLOSE_ACCOUNT} {name} asks for their {' and '.join(work) or 'customer'} account to be "
                f"closed and their details erased. Reach them at: {contact}.",
                priority="high",
            )
            asked = await self._keep(asked)
            await self._audit(principal, "account.closure_requested", asked, resource=("user", uid))
        await self._confirm(asked)
        return await self._own_view(asked)

    async def _numbered(self, asked: SupportTicket) -> SupportTicket:
        """With a number that no other request has. (A rider's emergency does not wait for this look.)"""
        number = await unused_code(self.repos.tickets, "reference", "HELP-")
        return asked.model_copy(update={"reference": number})

    async def _keep(self, asked: SupportTicket) -> SupportTicket:
        """A new request, or the very same one from some minutes ago: a phone that got no answer sends it again, and a
        double tap sends it twice at the same moment. Both would be one more complaint about the shop."""
        asked = await self._numbered(asked)
        same = json.dumps(
            [
                *(asked.opened_by, asked.opened_by_role, asked.order_id, asked.restaurant_id),
                *(asked.category, asked.description, asked.payment_reference),
                [(line.line, line.quantity) for line in asked.lines],
            ]
        )
        window = int(asked.created_at.timestamp() // SENT_TWICE.total_seconds())
        ids = [hashlib.sha256(f"{same}:{at}".encode()).hexdigest()[:32] for at in (window, window - 1)]

        async def fn(tx: Transaction) -> SupportTicket:
            docs = [await tx.get(self.repos.tickets.path(ticket_id)) for ticket_id in ids]
            for known in (self.repos.tickets.parse(doc) for doc in docs if doc):
                if is_active(known) and asked.created_at - known.created_at < SENT_TWICE:
                    return known
            # The place is taken when the same words were answered and closed within these minutes.
            new = asked if docs[0] else asked.model_copy(update={"id": ids[0]})
            tx.create(self.repos.tickets.path(new.id), to_doc(new))
            return new

        return await self.repos.store.run_transaction(fn)

    async def mine(
        self, principal: Principal, role: Literal["customer", "rider", "shop"] | None = None
    ) -> list[dict[str, Any]]:
        """The newest first; with `role` only what they asked as a customer, a rider or a shop."""
        tickets = [t for t in await self._of(principal.uid) if role is None or t.opened_by_role == role]
        refunds = await self._refunds(tickets)
        targets, now = await self._targets(), utcnow()
        return [
            own_view(t, targets, now, refund=_refund_for(refunds.get(t.id, []), t.opened_by)) for t in tickets
        ]

    async def one(self, principal: Principal, ticket_id: str) -> dict[str, Any]:
        return await self._own_view(await self._mine(principal, ticket_id))

    async def reply(self, principal: Principal, ticket_id: str, data: TicketText) -> dict[str, Any]:
        """They write more. From then on they wait for an answer again."""
        targets = await self._targets()

        def write(ticket: SupportTicket, now: datetime) -> dict[str, Any]:
            _theirs(principal, ticket)
            if not can_do(ticket, targets, now)["reply"]:
                raise InvalidTransition(
                    "This request is closed. Say that it is not solved to open it again",
                    details={"code": "ticket_closed"},
                )
            if len(ticket.messages) >= MESSAGES_PER_TICKET:
                raise InvalidTransition("This request is full. Please send a new one")
            return {
                "messages": [
                    *said(ticket),
                    TicketMessage(at=now, sender=ticket.opened_by_role, text=data.text),
                ],
                "waits_since": waiting_since(ticket) or now,
            }

        _, ticket = await self._change(ticket_id, write)
        return await self._own_view(ticket)

    async def add_photo(self, principal: Principal, ticket_id: str, data: str) -> dict[str, Any]:
        targets = await self._targets()

        def room(ticket: SupportTicket, now: datetime) -> None:
            _theirs(principal, ticket)
            if not can_do(ticket, targets, now)["photo"]:
                raise InvalidTransition(
                    "This request has all the photos it can take"
                    if is_active(ticket)
                    else "This request is closed"
                )

        room(await self._mine(principal, ticket_id), utcnow())
        raw = read_upload(data, "The photo could not be read")
        content_type = check_upload(raw, PHOTOS)
        path = f"support/{ticket_id}/{hashlib.sha256(raw).hexdigest()[:20]}.{EXTENSIONS[content_type]}"

        def add(ticket: SupportTicket, now: datetime) -> dict[str, Any]:
            if any(p.path == path for p in ticket.photos):
                return {}  # sent twice
            room(ticket, now)
            photo = TicketPhoto(path=path, content_type=content_type, at=now)
            return {"photos": [*ticket.photos, photo]}

        await self.files.put(path, raw, content_type)
        try:
            _, ticket = await self._change(ticket_id, add)
        except Exception:
            kept = await self.repos.tickets.get(ticket_id)
            if kept is None or all(p.path != path for p in kept.photos):
                await self.files.delete(path)  # no ticket names it, so nobody would ever look for it
            raise
        return await self._own_view(ticket)

    async def photo(self, principal: Principal, ticket_id: str, number: int) -> tuple[bytes, str]:
        """For the person who sent it, and for our team."""
        ticket = await self.repos.tickets.get(ticket_id)
        if ticket is None or not (
            ticket.opened_by == principal.uid or principal.can(Permission.SUPPORT_MANAGE)
        ):
            raise NotFound("Ticket not found")
        if not 0 <= number < len(ticket.photos):
            raise NotFound("Photo not found")
        return await self.files.get(ticket.photos[number].path)

    async def pass_on(self, principal: Principal, ticket_id: str, data: TicketReason) -> dict[str, Any]:
        """They want somebody more senior to look at it: it takes too long, or the answer did not help."""
        targets = await self._targets()

        def write(ticket: SupportTicket, now: datetime) -> dict[str, Any]:
            _theirs(principal, ticket)
            if not can_do(ticket, targets, now)["escalate"]:
                raise InvalidTransition(_cannot_pass_on(ticket))
            return {
                **_passed_on(ticket, now, data.reason or "They asked for somebody more senior"),
                "messages": [
                    *said(ticket),
                    TicketMessage(
                        at=now,
                        sender=ticket.opened_by_role,
                        text=data.reason or "Please pass this on to a senior member of your team.",
                    ),
                ],
                "waits_since": waiting_since(ticket) or now,
            }

        _, ticket = await self._change(ticket_id, write)
        await self._audit(principal, "ticket.passed_on", ticket)  # what they wrote is on the ticket
        return await self._own_view(ticket)

    async def reopen(self, principal: Principal, ticket_id: str, data: TicketText) -> dict[str, Any]:
        """It is not solved after all."""
        targets = await self._targets()

        def write(ticket: SupportTicket, now: datetime) -> dict[str, Any]:
            _theirs(principal, ticket)
            if not can_do(ticket, targets, now)["reopen"]:
                raise InvalidTransition(
                    "This request is still open: write a message instead"
                    if is_active(ticket)
                    else "This request is closed for good. Please send a new one and mention "
                    f"{reference_of(ticket)}"
                )
            rated = [_note(now, "Yummy Chops", f"They had given it {ticket.rating} of 5 stars")]
            return {
                "status": "open",
                "reopened": ticket.reopened + 1,
                "reopened_at": now,
                "resolved_at": None,
                "waits_since": now,
                "priority": more_urgent(ticket.priority),
                "escalation_reason": None,
                "rating": None,
                "rating_comment": None,
                "messages": [
                    *said(ticket),
                    TicketMessage(at=now, sender=ticket.opened_by_role, text=data.text),
                ],
                "notes": [*ticket.notes, *(rated if ticket.rating else [])],
            }

        _, ticket = await self._change(ticket_id, write)
        await self._audit(principal, "ticket.reopened", ticket)
        return await self._own_view(ticket)

    async def rate(self, principal: Principal, ticket_id: str, data: TicketRating) -> dict[str, Any]:
        targets = await self._targets()

        def write(ticket: SupportTicket, now: datetime) -> dict[str, Any]:
            _theirs(principal, ticket)
            if not can_do(ticket, targets, now)["rate"]:
                raise InvalidTransition(
                    "You can rate our help once your request is solved"
                    if is_active(ticket)
                    else "You rated this already"
                )
            return {"rating": data.stars, "rating_comment": data.comment}

        _, ticket = await self._change(ticket_id, write)
        return await self._own_view(ticket)

    async def forget(self, uid: str, order_ids: Sequence[str], clean: Callable[[str], str]) -> int:
        """Somebody deleted their account. What they wrote to us goes, with their photos: any of it can say who they are.
        What we answered, and what others and the watch wrote about their orders, stays without them (`clean`). What was
        still open is closed: nobody is there to read an answer."""
        now = utcnow()

        def tidy(text: str | None, most: int = 2000) -> str | None:
            return clean(text)[:most] if text else text

        def written(ticket: SupportTicket, own: bool) -> dict[str, Any]:
            answer = ticket.shop_response
            theirs = ticket.opened_by_role if own else None
            return {
                "messages": [
                    m.model_copy(update={"text": GONE if m.sender == theirs else tidy(m.text)})
                    for m in ticket.messages
                ],
                "resolution": tidy(ticket.resolution),
                "shop_response": answer and answer.model_copy(update={"text": tidy(answer.text)}),
                "notes": [{**n, "text": tidy(str(n.get("text") or ""))} for n in ticket.notes],
            }

        own = await self.repos.tickets.find(where=[("opened_by", "==", uid)])
        for ticket in own:
            await self.files.delete_folder(f"support/{ticket.id}")
            gone = {"opened_by_name": None, "photos": [], "location": None, "description": GONE}
            gone |= {"rating_comment": None, "escalation_reason": None}
            left = written(ticket, True)
            if is_active(ticket):
                gone |= {"status": "closed", "resolved_at": now, "waits_since": None}
                left["notes"] = [*left["notes"], _note(now, "Yummy Chops", "They deleted their account")]
            await self.repos.tickets.update(ticket.id, to_doc({**left, **gone}))
        for ids in batched(order_ids, 30):
            for ticket in await self.repos.tickets.find(where=[("order_id", "in", list(ids))]):
                if ticket.opened_by == uid:
                    continue
                said = {
                    "description": tidy(ticket.description),
                    "rating_comment": tidy(ticket.rating_comment, 1000),
                    "escalation_reason": tidy(ticket.escalation_reason),
                }
                await self.repos.tickets.update(ticket.id, to_doc({**written(ticket, False), **said}))
        return len(own)

    # ============================================================================ a rider's emergency
    async def emergency(
        self,
        principal: Principal,
        description: str,
        location: GeoPoint | None,
        age_seconds: int | None = None,
    ) -> dict[str, Any]:
        """A rider in trouble. The alert is kept with where they are and when that was known, and the order they
        are on; every Command Centre page shows it until it is dealt with, and the log line below is what an alert
        in Cloud Monitoring listens for (docs/PRODUCTION_READINESS.md)."""
        now = utcnow()
        rider = await self.repos.riders.get(principal.uid)
        located_at = now - timedelta(seconds=age_seconds) if location and age_seconds is not None else None
        if location is None and rider is not None and rider.last_location is not None:
            location, located_at = rider.last_location, rider.last_location_at
        ticket = _new(
            principal.uid,
            now,
            role="rider",
            name=rider.name if rider else principal.name,
            order_id=rider.active_order_ids[0] if rider is not None and rider.active_order_ids else None,
            category="rider",
            description=f"{EMERGENCY}{description}",
            priority="urgent",
            status="escalated",
            escalated_at=now,
            emergency=True,
            location=location,
            located_at=located_at,
        )
        await self.repos.tickets.create(ticket)
        log_event(logger, "rider emergency", logging.CRITICAL, ticket_id=ticket.id, rider_id=principal.uid)
        return await self._own_view(ticket)

    async def emergency_location(self, principal: Principal, ticket_id: str, location: GeoPoint) -> None:
        """Where the rider is now: the alert goes out at once, and the position follows when the phone has it."""
        ticket = await self.repos.tickets.get(ticket_id)
        if ticket is None or not ticket.emergency or ticket.opened_by != principal.uid:
            raise NotFound("Alert not found")
        if not is_active(ticket):
            raise InvalidTransition("This alert is closed; send a new one if you still need help")
        await self.repos.tickets.update(ticket_id, {"location": to_doc(location), "located_at": utcnow()})

    async def emergencies(self, principal: Principal) -> list[dict[str, Any]]:
        """Alerts still open, newest first, with everything needed to reach the rider."""
        require(principal, Permission.SUPPORT_MANAGE)
        tickets = await self.repos.tickets.find(
            where=[("emergency", "==", True), ("status", "in", list(ACTIVE))], limit=50
        )
        now = utcnow()
        alerts = []
        for t in sorted(tickets, key=lambda t: t.created_at, reverse=True):
            rider = await self.repos.riders.get(t.opened_by)
            alerts.append(
                {
                    "id": t.id,
                    "reference": reference_of(t),
                    "status": t.status,
                    "assigned_to": t.assigned_to,
                    "assigned_name": t.assigned_name,
                    "description": t.description.removeprefix(EMERGENCY),
                    "created_at": t.created_at,
                    "order_id": t.order_id,
                    "location": t.location,
                    "location_age_seconds": max(0, int((now - t.located_at).total_seconds()))
                    if t.located_at
                    else None,
                    "rider": {
                        "uid": t.opened_by,
                        "name": rider.name if rider else None,
                        "phone": rider.phone if rider else None,
                        "vehicle": rider.vehicle.value if rider else None,
                    },
                }
            )
        return alerts

    # ============================================================================ our team
    async def list(
        self,
        principal: Principal,
        status: str | None = None,
        *,
        category: str | None = None,
        restaurant_id: str | None = None,
        rider_id: str | None = None,
        assigned_to: str | None = None,
        overdue: bool = False,
        q: str | None = None,
        before: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Those to work on with the most urgent first, or older ones with the newest first (`before` turns the page).
        Alerts of the order watch have their own page, unless they are asked for."""
        require(principal, Permission.SUPPORT_MANAGE)
        if assigned_to == "me":
            assigned_to = principal.uid
        targets, now = await self._targets(), utcnow()
        if q and q.strip():
            found = await self._search(q.strip())
        else:
            found = await self._find(status, category, restaurant_id, rider_id, assigned_to, before)

        def wanted(t: SupportTicket) -> bool:
            return (
                (t.category == category if category else t.category in REQUESTS)
                and (status is None or (is_active(t) if status == "active" else t.status == status))
                and (restaurant_id is None or t.restaurant_id == restaurant_id)
                and (rider_id is None or _of_rider(t, rider_id))
                and (assigned_to is None or t.assigned_to == assigned_to)
                and (not overdue or is_overdue(t, targets, now))
                and _may_read(principal, t)
            )

        kept = [t for t in found if wanted(t)]
        if status == "active" or overdue:
            kept = by_urgency(kept, targets)
        kept = kept[:SHOWN_AT_ONCE]
        refunds = await self._refunds(kept)
        riders = await self.repos.riders.get_many(sorted({t.rider_id for t in kept if t.rider_id}))
        return [
            team_view(
                t,
                targets,
                now,
                refund=_refund_for(refunds.get(t.id, [])),
                rider_name=riders[t.rider_id].name if t.rider_id in riders else None,
            )
            for t in kept
        ]

    async def get(self, principal: Principal, ticket_id: str) -> dict[str, Any]:
        require(principal, Permission.SUPPORT_MANAGE)
        ticket = await self.repos.tickets.get(ticket_id)
        if ticket is None:
            raise NotFound("Ticket not found")
        if not _may_read(principal, ticket):
            raise PermissionDenied("You do not have permission to perform this action")
        return await self._team_view(ticket, principal)

    async def about_order(self, order_id: str) -> list[dict[str, Any]]:
        """What people wrote to us about an order, the newest first."""
        tickets = await self.repos.tickets.find(where=[("order_id", "==", order_id)], limit=100)
        return [
            {
                "id": t.id,
                "reference": reference_of(t),
                "category_label": label(t),
                "status": t.status,
                "status_label": STATUS_IN_WORDS[t.status],
                "created_at": t.created_at,
            }
            for t in sorted(tickets, key=lambda t: t.created_at, reverse=True)
            if t.category in REQUESTS
        ]

    async def update(self, principal: Principal, ticket_id: str, data: TicketUpdate) -> dict[str, Any]:
        """Somebody of our team answers, writes a note, takes it on, passes it on, gives money back or closes it."""
        require(principal, Permission.SUPPORT_MANAGE)
        ticket = await self.repos.tickets.get(ticket_id)
        if ticket is None or ticket.category not in REQUESTS:
            raise NotFound("Ticket not found")
        name = principal.name or "Our team"
        assigned = await self._assigned(principal, data)
        asked = data.refund_amount_kobo or data.reason_code
        step = await self._give_back(principal, ticket, data) if asked else None

        def write(current: SupportTicket, now: datetime) -> dict[str, Any]:
            changes = _by_team(current, now, data, name, assigned, principal.uid)
            if step is not None and step not in current.refund_steps:
                changes["refund_steps"] = [*current.refund_steps, step]
            return changes

        before, after = await self._change(ticket_id, write)
        await self._tell(before, after, data)
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="ticket.updated",
            resource_type="support_ticket",
            resource_id=ticket.id,
            details={
                "status": after.status,
                "answered": bool(data.resolution),
                "note": bool(data.note),
                "assigned_to": after.assigned_to,
                "priority": after.priority,
                "category": after.category,
                "refund_amount_kobo": data.refund_amount_kobo,
                "reason_code": data.reason_code,
            },
        )
        return await self._team_view(after, principal)

    async def stats(self, principal: Principal, days: int = 30) -> dict[str, Any]:
        """How the desk is doing, from the requests of the last days."""
        require(principal, Permission.SUPPORT_MANAGE)
        days = max(1, min(days, 90))
        now = utcnow()
        tickets = await self.repos.tickets.find(
            where=[("created_at", ">=", now - timedelta(days=days))], limit=10_000
        )
        return {"days": days, **figures(tickets, await self._targets(), now)}

    async def counts(self) -> dict[str, int]:
        targets, now = await self._targets(), utcnow()
        waiting = [t for t in await self._active() if t.category in REQUESTS]
        return {"open": len(waiting), "overdue": sum(is_overdue(t, targets, now) for t in waiting)}

    async def pass_on_late(self) -> dict[str, int]:
        """Every few minutes: what waits longer than we want goes up, once. Whoever asked is not told: nobody of us has
        looked at it yet."""
        targets, now = await self._targets(), utcnow()
        passed_on = 0
        for ticket in await self._active(("open", "in_progress")):
            if ticket.category not in REQUESTS or not _is_late(ticket, targets, now):
                continue

            def write(current: SupportTicket, at: datetime) -> dict[str, Any]:
                if not _is_late(current, targets, at):
                    return {}
                why = "Not answered in time" if waiting_since(current) else "Not solved in time"
                note = _note(at, "Yummy Chops", f"{why}. {_held_by(current)}".strip())
                return {**_passed_on(current, at, why), "notes": [*current.notes, note]}

            try:
                _, after = await self._change(ticket.id, write)
                if after.escalated_at is None or after.escalated_at == ticket.escalated_at:
                    continue
                passed_on += 1
                log_event(logger, "support ticket late", logging.WARNING, ticket_id=ticket.id)
                await self.audit.record(
                    actor_id="system",
                    actor_roles=["system"],
                    action="ticket.passed_on",
                    resource_type="support_ticket",
                    resource_id=ticket.id,
                    details={"reason": after.escalation_reason, "priority": after.priority},
                )
            except Exception:  # one odd ticket must not keep the others waiting
                logger.exception("ticket not passed on", extra={"extra_fields": {"ticket_id": ticket.id}})
        return {"tickets_passed_on": passed_on}

    async def never_came(self, principal: Principal, order_id: str, words: str) -> Order:
        """A customer says that an order did not arrive. It goes under review, and the request is made here as well as by
        that news: one of them can fail. When it is under review already, because they pressed twice or our team was
        quicker, their words still have to reach us."""
        again = False
        try:
            order = await self.orders.dispute(principal, order_id, words or IN_WORDS["not_received"])
        except InvalidTransition:
            order, again = await self.orders.get(order_id), True
            if order.status != OrderStatus.DISPUTED or order.is_leg:
                raise
        step = await self.orders.last_step(order_id, OrderStatus.DISPUTED)
        await self._never_came(order, words, step.id if step else order_id, again=again)
        return order

    async def on_order_disputed(self, payload: Mapping[str, Any]) -> None:
        """A customer says that an order never came: it waits for us, so it is a request like any other. Our team finds it on
        its list, and the customer can add to it and sees what becomes of it."""
        if payload.get("actor_type") != ActorType.CUSTOMER.value:
            return
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order is not None:
            words = str((payload.get("metadata") or {}).get("reason") or "")
            await self._never_came(order, words, str(payload["event_id"]))

    async def _never_came(self, order: Order, words: str, step_id: str, *, again: bool = False) -> None:
        """One request for each time that an order goes under review: the event, or their tap, can come twice. What they
        say while we look into it is added to the request. `again`: they say it about an order that is under review."""
        words = words.strip()
        about = [
            t
            for t in await self._of(order.customer_id)
            if (t.order_id, t.category) == (order.id, "not_received")
        ]
        for ticket in about:
            if is_active(ticket):
                await self._change(ticket.id, lambda t, now: _more_words(t, words, now))
                return
        if again and any(t.id == step_id for t in about):  # we answered, and it is still not there
            step_id = f"{step_id}-{len(about) + 1}"
        ticket = _new(
            order.customer_id,
            utcnow(),
            role="customer",
            name=order.customer_name,
            order=order,
            id=step_id,
            restaurant_id=None if order.is_parcel or order.is_waybill else order.restaurant_id,
            restaurant_name=None if order.is_parcel or order.is_waybill else order.restaurant_name,
            category="not_received",
            description=(words or IN_WORDS["not_received"])[:2000],
            priority=priority_of("not_received"),
        )
        try:
            await self.repos.tickets.create(await self._numbered(ticket))
        except Conflict:
            return

    async def on_order_decided(self, payload: Mapping[str, Any]) -> None:
        """Our team decided on the order's page about one that a customer says never came. That answers what they wrote to us,
        which would wait on our list otherwise, and be passed on as late."""
        to = payload.get("to")
        ours = payload.get("actor_type") == ActorType.STAFF.value
        if not ours or payload.get("from") != OrderStatus.DISPUTED.value:
            return
        if (payload.get("metadata") or {}).get("ticket_id"):
            return  # decided from the request itself: the answer is what they typed there
        order = await self.repos.orders.get(str(payload["order_id"]))
        if order is None:
            return
        step, refund = str(payload["event_id"]), to == OrderStatus.REFUND_PENDING.value
        words = MONEY_ASKED_FOR if refund else COUNTS_AS_DONE

        def write(ticket: SupportTicket, now: datetime) -> dict[str, Any]:
            if not is_active(ticket) or any(n.get("step_id") == step for n in ticket.notes):
                return {}
            how = "The refund was asked for" if refund else "The order was completed"
            note = _note(now, "Yummy Chops", f"{how} on the order's page", step_id=step)
            return {
                "status": "resolved",
                "resolved_at": now,
                "resolution": words,
                "waits_since": None,
                "first_answer_at": ticket.first_answer_at or now,
                "messages": [*said(ticket), TicketMessage(at=now, sender="team", text=words)],
                "notes": [*ticket.notes, note],
                "refund_steps": [*ticket.refund_steps, *([step] if refund else [])],
            }

        for ticket in await self._of(order.customer_id):
            if (ticket.order_id, ticket.category) != (order.id, "not_received"):
                continue
            before, after = await self._change(ticket.id, write)
            answered = after.status == "resolved" and any(n.get("step_id") == step for n in after.notes)
            if answered and not refund:  # a refund has its own news; this one twice is told once
                await self._tell(before, after, TicketUpdate(status="resolved", resolution=words))

    async def _answered_with(self, payload: Mapping[str, Any]) -> str | None:
        """The request that a refund was the answer to: it names it, or it was asked for on the order's page."""
        if payload.get("ticket_id") or not payload.get("order_id"):
            return payload.get("ticket_id")
        if payload.get("reason_code") in OTHER_PAYMENT:
            return None
        about = await self.repos.tickets.find(where=[("order_id", "==", str(payload["order_id"]))], limit=100)
        answered = [t for t in about if t.category == "not_received" and t.refund_steps]
        return max(answered, key=lambda t: t.created_at).id if answered else None

    async def on_refund_rejected(self, payload: Mapping[str, Any]) -> None:
        """Finance did not agree to the refund that a ticket promised: it is not solved."""
        ticket_id = await self._answered_with(payload)
        if ticket_id is None:
            return
        refund_id = str(payload.get("refund_id"))

        def write(ticket: SupportTicket, now: datetime) -> dict[str, Any]:
            if any(n.get("refund_id") == refund_id for n in ticket.notes):
                return {}
            why = str(payload.get("note") or "").strip()
            note = _note(
                now, "Finance", f"The refund was not approved{f': {why}' if why else ''}", refund_id=refund_id
            )
            again = {
                "status": "open",
                "resolved_at": None,
                "reopened_at": now,
                "waits_since": now,
                "priority": more_urgent(ticket.priority),
            }
            return {"notes": [*ticket.notes, note], **({} if is_active(ticket) else again)}

        try:
            await self._change(ticket_id, write)
        except NotFound:
            return

    # ============================================================================ the shop
    async def complaints(self, principal: Principal, restaurant_id: str) -> list[dict[str, Any]]:
        """What customers reported about the shop's orders: the newest first."""
        require_restaurant(principal, restaurant_id, "orders")
        tickets = await self.repos.tickets.find(
            where=[("restaurant_id", "==", restaurant_id)], order_by=[("created_at", "desc")], limit=200
        )
        return [shop_view(t) for t in tickets if is_complaint(t)][:100]

    async def shop_reply(
        self, principal: Principal, restaurant_id: str, ticket_id: str, data: TicketText
    ) -> dict[str, Any]:
        """The shop says what happened. Our team reads it before it decides."""
        require_restaurant(principal, restaurant_id, "orders")

        def write(ticket: SupportTicket, now: datetime) -> dict[str, Any]:
            if ticket.restaurant_id != restaurant_id or not is_complaint(ticket):
                raise NotFound("Complaint not found")
            if not is_active(ticket):
                raise InvalidTransition("Our team has closed this complaint already")
            return {"shop_response": ShopResponse(at=now, by_name=principal.name, text=data.text)}

        _, ticket = await self._change(ticket_id, write)
        await self._audit(principal, "ticket.shop_answered", ticket)
        return shop_view(ticket)

    # ============================================================================ helpers
    async def _targets(self) -> SupportTargets:
        return (await self.limits.get()).support

    async def _change(self, ticket_id: str, change: Change) -> tuple[SupportTicket, SupportTicket]:
        """The ticket before and after. An empty change writes nothing."""
        path = self.repos.tickets.path(ticket_id)

        async def fn(tx: Transaction) -> tuple[SupportTicket, SupportTicket]:
            doc = await tx.get(path)
            ticket = self.repos.tickets.parse(doc) if doc else None
            if ticket is None or ticket.category not in REQUESTS:
                raise NotFound("Ticket not found")
            now = utcnow()
            changes = change(ticket, now)
            if not changes:
                return ticket, ticket
            changes["updated_at"] = now
            tx.update(path, to_doc(changes))
            return ticket, ticket.model_copy(update=changes)

        return await self.repos.store.run_transaction(fn)

    async def _mine(self, principal: Principal, ticket_id: str) -> SupportTicket:
        ticket = await self.repos.tickets.get(ticket_id)
        if ticket is None or ticket.category not in REQUESTS:
            raise NotFound("Request not found")
        _theirs(principal, ticket)
        return ticket

    async def _of(self, uid: str, limit: int = 50) -> list[SupportTicket]:
        tickets = await self.repos.tickets.find(
            where=[("opened_by", "==", uid)], order_by=[("created_at", "desc")], limit=limit
        )
        return [t for t in tickets if t.category in REQUESTS]

    async def _active(self, statuses: Iterable[str] = ACTIVE) -> list[SupportTicket]:
        """Those that wait longest first: when there are more than we read, the oldest are not the ones left out."""
        return await self.repos.tickets.find(
            where=[("status", "in", list(statuses))], order_by=[("created_at", "asc")], limit=READ_AT_ONCE
        )

    async def _find(
        self,
        status: str | None,
        category: str | None,
        restaurant_id: str | None,
        rider_id: str | None,
        assigned_to: str | None,
        before: datetime | None,
    ) -> list[SupportTicket]:
        """One query on the narrowest thing asked for; `list` sees to the rest."""
        if status == "active":
            return await self._active()
        where: list[Any] = []
        if rider_id:  # what they asked, and what was asked about the orders that they carried
            time = [("created_at", "<", before)] if before is not None else []
            found: dict[str, SupportTicket] = {}
            for field in ("opened_by", "rider_id"):
                its = await self.repos.tickets.find(
                    where=[(field, "==", rider_id), *time],
                    order_by=[("created_at", "desc")],
                    limit=READ_AT_ONCE,
                )
                found |= {t.id: t for t in its}
            return sorted(found.values(), key=lambda t: t.created_at, reverse=True)
        if restaurant_id:
            where.append(("restaurant_id", "==", restaurant_id))
        elif assigned_to:
            where.append(("assigned_to", "==", assigned_to))
        elif category:
            where.append(("category", "==", category))
        elif status:
            where.append(("status", "in", [status]))
        if before is not None:
            where.append(("created_at", "<", before))
        return await self.repos.tickets.find(
            where=where, order_by=[("created_at", "desc")], limit=READ_AT_ONCE
        )

    async def _search(self, q: str) -> list[SupportTicket]:
        """By what somebody reads out on the phone: the ticket's number, an order's code, or a payment reference."""
        code = q.upper().removeprefix("#")
        for field, value in (
            ("reference", code if code.startswith("HELP-") else f"HELP-{code}"),
            ("order_code", code),
            ("payment_reference", q),
            ("order_id", q),
            ("id", q),
        ):
            found = await self.repos.tickets.find(where=[(field, "==", value)], limit=50)
            if field == "payment_reference" and (paid := await self.payments.orders_paid_with(value)):
                about = await self.repos.tickets.find(where=[("order_id", "in", paid)], limit=50)
                found = list({t.id: t for t in (*found, *about)}.values())
            if found:
                return sorted(found, key=lambda t: t.created_at, reverse=True)
        # Tickets from before they had a number of their own show the start of their id as one.
        start = code.removeprefix("HELP-").lower()
        if len(start) != 6:
            return []
        old = await self.repos.tickets.find(where=[("id", ">=", start), ("id", "<", f"{start}g")], limit=5)
        return [t for t in old if t.reference is None]

    async def _name(self, principal: Principal, role: Requester) -> str | None:
        if role == "rider":
            rider = await self.repos.riders.get(principal.uid)
            return rider.name if rider else principal.name
        if role == "customer":
            profile = await self.repos.customers.get(principal.uid)
            return (profile.display_name if profile else None) or principal.name
        return principal.name

    async def _assigned(self, principal: Principal, data: TicketUpdate) -> tuple[str, str] | None:
        """Who has the ticket from now on; None for nobody (or for no change: see `_by_team`)."""
        if data.assigned_to is None:
            return None
        if data.assigned_to in ("me", principal.uid):
            return principal.uid, principal.name or "Our team"
        claims = await self.identity.get_claims(data.assigned_to)
        roles = claims.get("roles")
        person = Principal(
            uid=data.assigned_to, roles=frozenset(roles if isinstance(roles, (list, tuple, set)) else ())
        )
        if not person.can(Permission.SUPPORT_MANAGE):
            raise ValidationFailed(
                "This person can't work on tickets", details={"field": "assigned_to", "code": "not_our_team"}
            )
        known = await self.identity.lookup(data.assigned_to)
        return data.assigned_to, known.get("name") or known.get("email") or "Our team"

    async def _give_back(self, principal: Principal, ticket: SupportTicket, data: TicketUpdate) -> str | None:
        """Asks for the money; which step of the order did. Pressed again because the answer could not be saved the first
        time: the money was asked for, and is not asked for twice."""
        if not ticket.order_id:
            raise ValidationFailed("Refunds need an order")
        require(principal, Permission.REFUNDS_REQUEST)
        order = await self.orders.get(ticket.order_id)
        step = await self.orders.last_step(order.id, OrderStatus.REFUND_PENDING)
        if step is not None and order.status in MONEY_BACK and _unanswered(ticket, step):
            amount = int(step.metadata.get("refund_amount_kobo") or 0)
            if data.refund_amount_kobo not in (None, amount):
                raise Conflict(
                    f"{format_naira(amount)} was already asked for with this ticket. Send your answer with that amount",
                    details={"field": "refund_amount_kobo", "refund_amount_kobo": amount},
                )
            return step.id
        if why := no_refund_now(order):
            raise InvalidTransition(why)
        if not order.completed_at:
            # Refunding now stops the order (the kitchen and the rider are told to stop), and in full.
            require(principal, Permission.ORDERS_INTERVENE)
        usual = FROM_CATEGORY.get(data.category or ticket.category) if order.completed_at else None
        refund = await self.orders.refund_by_team(
            principal,
            order,
            reason_code=data.reason_code or usual,
            amount_kobo=data.refund_amount_kobo,
            liability=data.refund_liability,
            lines=data.lines,
        )
        reason = f"Support ticket {reference_of(ticket)}: {label(ticket)}"  # the answer is on the ticket
        await self.orders.transition(
            order.id,
            OrderStatus.REFUND_PENDING,
            actor_type=ActorType.STAFF,
            actor_id=principal.uid,
            reason=reason,
            patch=lambda o: off("staff", reason) if o.completed_at is None else {},
            metadata=lambda o: {**refund(o), "ticket_id": ticket.id},
        )
        step = await self.orders.last_step(order.id, OrderStatus.REFUND_PENDING)
        return step.id if step else None

    async def _refunds(self, tickets: Sequence[SupportTicket]) -> dict[str, list[dict[str, Any]]]:
        return await self.payments.refunds_of_tickets([t.id for t in tickets if t.order_id])

    async def _own_view(self, ticket: SupportTicket) -> dict[str, Any]:
        refunds = await self._refunds([ticket])
        return own_view(
            ticket,
            await self._targets(),
            utcnow(),
            refund=_refund_for(refunds.get(ticket.id, []), ticket.opened_by),
        )

    async def _team_view(self, ticket: SupportTicket, principal: Principal) -> dict[str, Any]:
        """On its own page: also what went back for its order in other ways, for whoever may ask for money."""
        refunds = await self._refunds([ticket])
        rider = await self.repos.riders.get(ticket.rider_id) if ticket.rider_id else None
        order = await self.repos.orders.get(ticket.order_id) if ticket.order_id else None
        view = team_view(
            ticket,
            await self._targets(),
            utcnow(),
            refund=_refund_for(refunds.get(ticket.id, [])),
            rider_name=rider.name if rider else None,
            order=order,
        )
        if order is None or not principal.can(Permission.REFUNDS_REQUEST):
            return view
        given = await self.payments.refunds_of(order)
        counts = [r for r in given if r["status"] not in ENDED_REFUNDS and r["things"]]
        return {**view, "order_refunds": given, "still_missing": still_missing(ticket, order, counts)}

    async def _confirm(self, ticket: SupportTicket) -> None:
        """It has arrived, with its number and when they hear from us: also for somebody who asked in a chat, or closed the
        page."""
        when = answer_text(ticket, await self._targets(), utcnow())
        await self.notifier.notify_user(
            ticket.opened_by,
            RECEIVED,
            f"{label(ticket)}, number {reference_of(ticket)}.{f' {when}' if when else ''}",
            _where(ticket),
            kind=Notice.SUPPORT,
            once=f"ticket:{ticket.id}:received",
        )

    async def _tell(self, before: SupportTicket, after: SupportTicket, data: TicketUpdate) -> None:
        """Whoever asked hears of an answer, and when their ticket moves on; not of what we do among ourselves. An answer
        that is sent again is told again, in case the first time ended before this: nobody hears it twice."""
        if after.description == GONE:
            return  # they deleted their account
        text = data.resolution
        again = text is not None and _said_last(before, text) and data.status == after.status
        moved = TICKET_NEWS.get(after.status) if again or after.status != before.status else None
        if moved is None and not text:
            return
        title, otherwise = moved or (ANSWERED, "")
        await self.notifier.notify_user(
            after.opened_by,
            title,
            (text or otherwise)[:300],
            _where(after),
            kind=Notice.SUPPORT,
            once=f"ticket:{after.id}:{len(said(after))}:{after.status}",
        )

    async def _audit(
        self,
        principal: Principal,
        action: str,
        ticket: SupportTicket,
        *,
        resource: tuple[str, str] | None = None,
        **details: Any,
    ) -> None:
        kind, resource_id = resource or ("support_ticket", ticket.id)
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action=action,
            resource_type=kind,
            resource_id=resource_id,
            details={"ticket_id": ticket.id, **{k: v for k, v in details.items() if v is not None}},
        )


# ---- small pieces ---------------------------------------------------------------------------------------------


def _more_words(ticket: SupportTicket, words: str, now: datetime) -> dict[str, Any]:
    known = {ticket.description, *(m.text for m in ticket.messages)}
    if not words or words in known or len(ticket.messages) >= MESSAGES_PER_TICKET:
        return {}
    return {
        "messages": [*said(ticket), TicketMessage(at=now, sender=ticket.opened_by_role, text=words)],
        "waits_since": waiting_since(ticket) or now,
    }


def _new(
    uid: str,
    now: datetime,
    *,
    role: Requester,
    name: str | None,
    order: Order | None = None,
    **fields: Any,
) -> SupportTicket:
    about = (
        {"order_id": order.id, "order_code": order.short_code, "rider_id": order.rider_id} if order else {}
    )
    known = {
        "id": uuid.uuid4().hex,
        "reference": f"HELP-{short_code()}",
        "opened_by": uid,
        "opened_by_role": role,
        "opened_by_name": name,
        "waits_since": now,
        "created_at": now,
        "updated_at": now,
    }
    return SupportTicket(**known | about | fields)


def _role(principal: Principal, order: Order | None, data: TicketInput) -> Requester:
    uid = principal.uid
    if data.role == "rider":
        if not principal.is_rider or (order is not None and order.rider_id != uid):
            raise PermissionDenied(
                "This is not one of your deliveries" if order else "Rider account required"
            )
        return "rider"
    if data.role == "shop":
        shop = data.restaurant_id or (order.restaurant_id if order else None)
        if shop is None:
            raise ValidationFailed("Choose the shop", details={"field": "restaurant_id"})
        if principal.restaurant_role(shop) is None or (order is not None and order.restaurant_id != shop):
            raise PermissionDenied("You do not have access to this shop")
        data.restaurant_id = shop
        return "shop"
    if order is None or order.customer_id == uid:
        return "customer"
    if data.role == "customer":  # it would count as a customer's complaint about the shop or the rider
        raise PermissionDenied("This is not one of your orders")
    if order.rider_id == uid:
        return "rider"
    return "shop" if principal.restaurant_role(order.restaurant_id) is not None else "team"


def _may_read(principal: Principal, ticket: SupportTicket) -> bool:
    """What the watch writes about money is for those who look after it, as on the alerts' own page."""
    return ticket.rule not in MONEY_RULES or principal.can(Permission.PAYMENTS_READ)


def _where(ticket: SupportTicket) -> dict[str, str]:
    """To which app the news of a request goes (its role says that), and which page a tap opens there."""
    about = {
        "order_id": ticket.order_id,
        "restaurant_id": ticket.restaurant_id if ticket.opened_by_role == "shop" else None,
    }
    return {
        "ticket_id": ticket.id,
        "role": ticket.opened_by_role,
        **{key: value for key, value in about.items() if value},
    }


def _things(order: Order | None, data: TicketInput) -> list[TicketLine]:
    """The things of the order that it is about, by the names we know."""
    if order is None:
        return []
    chosen: dict[int, int] = {}
    for wanted in data.lines:
        if wanted.line >= len(order.lines):
            raise ValidationFailed("Choose things that are part of the order", details={"field": "lines"})
        chosen[wanted.line] = min(wanted.quantity, order.lines[wanted.line].quantity)
    for item_id in data.missing_item_ids:
        at = next((i for i, line in enumerate(order.lines) if line.item_id == item_id), None)
        if at is None:
            raise ValidationFailed("Missing items must be part of the order")
        chosen.setdefault(at, order.lines[at].quantity)
    return [TicketLine(line=at, name=order.lines[at].name, quantity=n) for at, n in sorted(chosen.items())]


def _named(lines: Sequence[TicketLine]) -> str:
    return ", ".join(f"{line.quantity} × {line.name}" for line in lines)


def _theirs(principal: Principal, ticket: SupportTicket) -> None:
    if ticket.opened_by != principal.uid:
        raise NotFound("Request not found")


def _note(at: datetime, by: str, text: str, **more: str) -> dict[str, Any]:
    return {"at": at, "by": by, "text": text, **more}


def _of_rider(ticket: SupportTicket, rider_id: str) -> bool:
    """Asked by this rider (as a rider, not about what they ordered themselves) or about them."""
    return ticket.rider_id == rider_id or (ticket.opened_by == rider_id and ticket.opened_by_role == "rider")


def _held_by(ticket: SupportTicket) -> str:
    return f"It was with {ticket.assigned_name}." if ticket.assigned_name else ""


def _passed_on(ticket: SupportTicket, now: datetime, why: str) -> dict[str, Any]:
    """Somebody else has to take it: whoever had it did not get it solved."""
    return {
        "status": "escalated",
        "escalated_at": now,
        "escalation_reason": why,
        "priority": more_urgent(ticket.priority),
        "assigned_to": None,
        "assigned_name": None,
    }


def _cannot_pass_on(ticket: SupportTicket) -> str:
    if not is_active(ticket):
        return "This request is closed. Say that it is not solved to open it again"
    if ticket.escalated_at is not None or ticket.status == "escalated":
        return "A senior member of our team has your request already"
    return "Our team still has time to answer. You can pass it on when it takes longer than it should"


def _is_late(ticket: SupportTicket, targets: SupportTargets, now: datetime) -> bool:
    passed_on = ticket.escalated_at is not None and (
        ticket.reopened_at is None or ticket.escalated_at > ticket.reopened_at
    )
    return ticket.status in ("open", "in_progress") and not passed_on and is_overdue(ticket, targets, now)


def _unanswered(ticket: SupportTicket, step: OrderEvent) -> bool:
    """Whether this step asked for money for the ticket, and the ticket does not know of it: saving the answer failed."""
    if step.metadata.get("ticket_id") != ticket.id or step.id in ticket.refund_steps:
        return False
    return not any(m.sender == "team" and m.at > step.at for m in said(ticket))


def _said_last(ticket: SupportTicket, text: str) -> bool:
    """Our team's last words: a button that was pressed twice says them again."""
    last = said(ticket)[-1:]
    return bool(last) and last[0].sender == "team" and last[0].text == text


def _by_team(
    ticket: SupportTicket,
    now: datetime,
    data: TicketUpdate,
    name: str,
    assigned: tuple[str, str] | None,
    uid: str,
) -> dict[str, Any]:
    changes: dict[str, Any] = {}
    status = data.status or ("in_progress" if data.resolution and ticket.status == "open" else ticket.status)
    ends, was_active = status in ENDED, is_active(ticket)
    if data.resolution and not _said_last(ticket, data.resolution):
        changes["resolution"] = data.resolution
        changes["messages"] = [
            *said(ticket),
            TicketMessage(at=now, sender="team", by_name=name, text=data.resolution),
        ]
    if data.note and [(n.get("by"), n.get("text")) for n in ticket.notes[-1:]] != [(name, data.note)]:
        changes["notes"] = [*ticket.notes, _note(now, name, data.note)]
    if data.resolution or ends:
        changes["waits_since"] = None
        changes["first_answer_at"] = ticket.first_answer_at or now
    if status != ticket.status:
        changes["status"] = status
        if ends and was_active:
            changes["resolved_at"] = now
        elif not ends and not was_active:  # our team opened it again
            changes |= {"resolved_at": None, "reopened_at": now, "escalation_reason": None}
            if not data.resolution:
                changes["waits_since"] = now
        if status == "escalated":
            changes |= {"escalated_at": now, "escalation_reason": data.note or ticket.escalation_reason}
    if "assigned_to" in data.model_fields_set:
        changes["assigned_to"], changes["assigned_name"] = assigned or (None, None)
    elif ticket.assigned_to is None and (data.resolution or status in ("in_progress", "resolved")):
        changes["assigned_to"], changes["assigned_name"] = uid, name  # whoever acts first has it
    if data.priority is not None:
        changes["priority"] = data.priority
    if data.category is not None:
        changes["category"] = data.category
    return changes


#: How far a refund is, the least far first: a bill that friends split goes back to each of them.
_FAR: tuple[str, ...] = (
    "needs_attention",
    "failed",
    "requested",
    "approved",
    "processing",
    "succeeded",
    "called_off",
    "rejected",
)


def _refund_for(rows: Sequence[Mapping[str, Any]], payer: str | None = None) -> dict[str, Any] | None:
    """The refund that a ticket led to: for our team as it is, for whoever paid in their words. What was refused or called
    off is no money that comes: it counts only when there is nothing else, and then only the last time that we asked."""
    if payer is not None:
        rows = [r for r in rows if r["payer"] == payer]
    if not rows:
        return None
    last = {r["payment_id"]: r for r in rows}  # they come in the order in which they were asked for
    rows = [r for r in rows if r["status"] not in ENDED_REFUNDS] or list(last.values())
    least = min(rows, key=lambda r: _FAR.index(r["status"]))
    amount = sum(int(r["amount_kobo"]) for r in rows)
    if payer is None:
        return {
            "id": least["id"],
            "amount_kobo": amount,
            "status": least["status"],
            "decision_note": least["decision_note"],
        }
    destination, step = back_to(least["channel"], least["sent_to"]), REFUND_STEP[least["status"]]
    return {
        "id": least["id"],
        # As far as this one: what has come already is not what they still wait for.
        "amount_kobo": sum(int(r["amount_kobo"]) for r in rows if REFUND_STEP[r["status"]] == step),
        "status": step,
        "text": refund_text(
            least["status"],
            destination,
            sent_at=least["sent_at"],
            paid_at=least["completed_at"],
            reason_code=least["reason_code"],
        ),
    }
