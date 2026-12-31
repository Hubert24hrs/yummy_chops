"""The people our team looks after in the Command Centre: finding a customer and what they ordered, asked for and were told;
blocking one; and who is on the team itself (docs/adr/0042-support-requests.md)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..domain.models import BlockedCustomer, CustomerProfile, Order, OrderEvent, PlainText
from ..domain.order_state import ActorType, OrderStatus
from ..domain.people import name_matches, order_code, phone_forms, waybill_code
from ..domain.reliability import shops_fault
from ..domain.search import words_of
from ..domain.support import STATUS_IN_WORDS, label, reference_of
from ..errors import NotFound, ValidationFailed
from ..ledger.audit import AuditLog
from ..repositories import Repositories
from ..security.rbac import RESTAURANT_ROLE_NAMES, STAFF_ROLES, Permission, Principal, Role, require
from .admin import AdminService, RolesInput
from .blocks import Blocks
from .infra import IdentityAdmin
from .notices import Notifier
from .payments import PaymentService

logger = logging.getLogger(__name__)

FOUND = 20
SHOWN = 20
ORDERS_COUNTED = 300
SEEN_AGAIN = timedelta(hours=1)
STAFF = {r.value for r in STAFF_ROLES}
AT_A_SHOP = {f"restaurant_{role}" for role in RESTAURANT_ROLE_NAMES}


def utcnow() -> datetime:
    return datetime.now(UTC)


class SearchInput(BaseModel):
    """Sent as a body: names, numbers and addresses don't belong in the address of a request, which is logged."""

    q: str = Field(min_length=2, max_length=120)


class EmailInput(BaseModel):
    email: str = Field(min_length=3, max_length=120, pattern=r"^\s*[^@\s]+@[^@\s]+\s*$")


class BlockInput(BaseModel):
    blocked: bool
    reason: PlainText = Field(min_length=3, max_length=300)


class StaffRolesInput(BaseModel):
    roles: list[Role] = Field(max_length=len(STAFF_ROLES))


class ShopRoleInput(BaseModel):
    role: Literal["owner", "manager", "staff"] | None  # None: they don't work there any more


def _may(person: Mapping[str, Any], permission: Permission) -> bool:
    return not person["disabled"] and Principal(uid=person["uid"], roles=frozenset(person["roles"])).can(
        permission
    )


class People:
    def __init__(
        self,
        repos: Repositories,
        payments: PaymentService,
        notifier: Notifier,
        identity: IdentityAdmin,
        audit: AuditLog,
        admin: AdminService,
        blocks: Blocks,
    ) -> None:
        self.repos = repos
        self.blocks = blocks
        self.payments = payments
        self.notifier = notifier
        self.identity = identity
        self.audit = audit
        self.admin = admin
        self._names: dict[str, tuple[datetime, str | None]] = {}

    # ============================================================================ customers
    async def search(self, principal: Principal, data: SearchInput) -> list[dict[str, Any]]:
        """By phone number, email address, the code of an order or the beginning of a name."""
        require(principal, Permission.USERS_READ)
        q = data.q.strip()
        if "@" in q:
            looks = [self._profiles("email", "in", list(dict.fromkeys([q, q.lower()])))]
            looks.append(self._blocked_as([], [q]))
        elif numbers := phone_forms(q):
            looks = [self._profiles("phone", "in", numbers), self._of_orders("customer_phone", "in", numbers)]
            looks.append(self._blocked_as([q], []))
        else:
            looks = [self._named(words_of(q))]
            if code := order_code(q):
                looks.insert(0, self._of_orders("short_code", "==", code))
            if code := waybill_code(q):
                looks.insert(0, self._of_orders("waybill.tracking_code", "==", code))
        found: dict[str, dict[str, Any]] = {}
        for rows in await asyncio.gather(*looks):
            for row in rows:
                found.setdefault(row["uid"], row)
        rows = await _all(self._with_a_number(row) for row in list(found.values())[:FOUND])
        # Who looked, and how much they got to see. Not what they typed: that is somebody's name or number.
        logger.info(
            "customers searched", extra={"extra_fields": {"staff_uid": principal.uid, "found": len(rows)}}
        )
        blocked = await self.repos.blocked_customers.get_many([r["uid"] for r in rows])
        marks = {r["uid"]: self.blocks.marks([r["phone"]], [r["email"]]) for r in rows}
        known = {
            m for b in await self.blocks.known_by([m for ms in marks.values() for m in ms]) for m in b.marks
        }
        return [
            {**row, "blocked": row["uid"] in blocked or not known.isdisjoint(marks[row["uid"]])}
            for row in rows
        ]

    async def _with_a_number(self, row: dict[str, Any]) -> dict[str, Any]:
        """Somebody whose account has none gave one with their orders: the last of them."""
        if row["phone"]:
            return row
        latest = await self.repos.orders.find(
            where=[("customer_id", "==", row["uid"])], order_by=[("created_at", "desc")], limit=5
        )
        return {**row, "phone": _number_in(latest)}

    async def _blocked_as(self, phones: list[str], emails: list[str]) -> list[dict[str, Any]]:
        """Whom we have blocked under this number or address: also when their account is deleted."""
        return [_row_of_nobody(b.uid) for b in await self.blocks.known_by(self.blocks.marks(phones, emails))]

    async def _profiles(self, field: str, op: str, value: Any) -> list[dict[str, Any]]:
        return [_row(p) for p in await self.repos.customers.find(where=[(field, op, value)], limit=FOUND)]

    async def _named(self, asked: list[str]) -> list[dict[str, Any]]:
        asked = [w for w in asked if len(w) > 1]
        if not asked:
            return []
        longest = max(asked, key=len)[:12]
        near = await self.repos.customers.find(where=[("search_names", "array_contains", longest)], limit=300)
        named = [p for p in near if name_matches(p.display_name, asked)]
        return [_row(p) for p in sorted(named, key=lambda p: (p.display_name or "").casefold())]

    async def _of_orders(self, field: str, op: str, value: Any) -> list[dict[str, Any]]:
        """Who placed these orders: also somebody without a profile, or with another number at the door."""
        orders = await self.repos.orders.find(where=[(field, op, value)], limit=200)
        latest: dict[str, Order] = {}
        for order in sorted(orders, key=lambda o: o.created_at, reverse=True):
            latest.setdefault(order.customer_id, order)
        profiles = await self.repos.customers.get_many(list(latest))
        return [
            _row(profiles[uid]) if uid in profiles else _row_of_order(order) for uid, order in latest.items()
        ]

    async def customer(self, principal: Principal, uid: str, *, known: bool = False) -> dict[str, Any]:
        """Everything our team needs to help one customer. What they like to eat and can't eat stays with them. `known`: they
        were there a moment ago (a block can outlive the account, and lifting it takes the last trace of them)."""
        require(principal, Permission.USERS_READ)
        profile, block, orders, tickets, refunds, notices = await asyncio.gather(
            self.repos.customers.get(uid),
            self.repos.blocked_customers.get(uid),
            self.repos.orders.find(
                where=[("customer_id", "==", uid)], order_by=[("created_at", "desc")], limit=ORDERS_COUNTED
            ),
            self.repos.tickets.find(
                where=[("opened_by", "==", uid)], order_by=[("created_at", "desc")], limit=SHOWN
            ),
            self.payments.refunds_to(uid, SHOWN),
            self.notifier.latest(uid, SHOWN),
        )
        if profile is None and not orders and block is None and not known:
            raise NotFound("Customer not found")
        block = block or next(iter(await self.blocks.known_by(self._marks(profile, orders))), None)
        logger.info(
            "customer page opened", extra={"extra_fields": {"staff_uid": principal.uid, "customer_uid": uid}}
        )
        ordered = [o for o in orders if o.status not in (OrderStatus.DRAFT, OrderStatus.PENDING_PAYMENT)]
        codes = {o.id: o.short_code for o in orders}
        who = _row(profile) if profile else _row_of_order(orders[0]) if orders else _row_of_nobody(uid)
        return {
            "customer": {**who, "phone": who["phone"] or _number_in(orders)},
            "blocked": block.model_dump(mode="json", exclude={"uid", "marks"}) if block else None,
            "counts": {
                "orders": len(ordered),
                "completed": sum(o.completed_at is not None for o in ordered),
                "called_off_by_customer": sum(
                    o.cancelled_by == "customer" and not shops_fault(o) for o in ordered
                ),
            },
            "orders": [
                {
                    "id": o.id,
                    "code": o.short_code,
                    "vertical": o.vertical.value,
                    "shop": o.restaurant_name,
                    "status": o.status.value,
                    "total_kobo": o.breakdown.total_kobo,
                    "created_at": o.created_at,
                }
                for o in orders[:SHOWN]
            ],
            "tickets": [
                {
                    "id": t.id,
                    "reference": reference_of(t),
                    "category": t.category,
                    "category_label": label(t),
                    "status": t.status,
                    "status_label": STATUS_IN_WORDS[t.status],
                    "order_id": t.order_id,
                    "created_at": t.created_at,
                }
                for t in tickets
            ],
            "refunds": [{**r, "order_code": codes.get(r.get("order_id") or "")} for r in refunds],
            "notices": notices,
        }

    def _marks(self, profile: CustomerProfile | None, orders: Sequence[Order]) -> list[str]:
        """The account's own number and address; a guest's number is the one they gave with their orders."""
        own = profile.phone if profile else None
        return self.blocks.marks(
            [own] if own else [o.customer_phone for o in orders], [profile.email] if profile else []
        )

    async def set_blocked(self, principal: Principal, uid: str, data: BlockInput) -> dict[str, Any]:
        """A blocked customer places no new orders, also as a new guest with the same number. The reason is for the team; the
        customer is asked to write to us. Somebody who may order again has no block left, whichever account it was set on."""
        require(principal, Permission.ORDERS_INTERVENE)
        profile, block, orders = await asyncio.gather(
            self.repos.customers.get(uid),
            self.repos.blocked_customers.get(uid),
            self.repos.orders.find(
                where=[("customer_id", "==", uid)], order_by=[("created_at", "desc")], limit=SHOWN
            ),
        )
        if profile is None and not orders and block is None:
            raise NotFound("Customer not found")
        marks = self._marks(profile, orders)
        if data.blocked:
            await self.repos.blocked_customers.save(
                BlockedCustomer(
                    uid=uid,
                    reason=data.reason,
                    by=principal.uid,
                    by_name=principal.name,
                    at=utcnow(),
                    marks=sorted({*marks, *(block.marks if block else ())}),
                )
            )
        else:
            for each in await self.blocks.known_by(marks):
                await self.repos.blocked_customers.delete(each.uid)
            await self.repos.blocked_customers.delete(uid)
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="customer.blocked" if data.blocked else "customer.unblocked",
            resource_type="customer",
            resource_id=uid,
            details={"reason": data.reason},
        )
        return await self.customer(principal, uid, known=True)

    # ============================================================================ names
    async def who_did(self, order: Order, events: Iterable[OrderEvent]) -> dict[str, str]:
        """The names of those who took the steps of an order, by their ids. Whose name we don't know is not in it."""
        names = {order.customer_id: order.customer_name, order.rider_id or "": order.rider_name}
        riders, others = set[str](), set[str]()
        for event in events:
            if event.actor_id in names:
                continue
            if event.actor_type == ActorType.RIDER:
                riders.add(event.actor_id)
            elif event.actor_type in (ActorType.STAFF, ActorType.RESTAURANT):
                others.add(event.actor_id)
        names |= {uid: r.name for uid, r in (await self.repos.riders.get_many(sorted(riders))).items()}
        names |= await self._called(sorted(others))
        return {uid: name for uid, name in names.items() if uid and name}

    async def _called(self, uids: Sequence[str]) -> dict[str, str | None]:
        """What the sign-in service calls these people. Kept for a while: an open page asks every few seconds."""
        now = utcnow()
        new = [uid for uid in uids if uid not in self._names or self._names[uid][0] < now - SEEN_AGAIN]
        try:
            people = await _all(self.identity.person(uid) for uid in new)
        except Exception:  # the page that shows them matters more
            logger.exception("names not found")
            people = []
        for uid, person in zip(new, people, strict=False):
            self._names[uid] = (now, person["name"] if person else None)
        return {uid: self._names[uid][1] for uid in uids if uid in self._names}

    # ============================================================================ our team
    async def seen(self, principal: Principal) -> None:
        """Somebody of the team is here. The first administrators get their role from a script, so this is also how the team's
        list comes to know them."""
        if not principal.is_staff:
            return
        try:
            known = await self.repos.get_user(principal.uid) or {}
            last = known.get("seen_at")
            if not known.get("staff") or last is None or last < utcnow() - SEEN_AGAIN:
                await self.repos.upsert_user(principal.uid, {"staff": True, "seen_at": utcnow()})
        except Exception:  # the page they opened matters more
            logger.exception("staff member not noted", extra={"extra_fields": {"uid": principal.uid}})

    async def team(self, principal: Principal) -> list[dict[str, Any]]:
        """Everybody with a role on our team."""
        require(principal, Permission.USERS_MANAGE_ROLES)
        return await self._team()

    async def colleagues(self, principal: Principal) -> list[dict[str, Any]]:
        """Who a request can be passed on to: a name is enough for that."""
        require(principal, Permission.SUPPORT_MANAGE)
        return [
            {"uid": p["uid"], "name": p["name"] or p["email"]}
            for p in await self._team()
            if _may(p, Permission.SUPPORT_MANAGE)
        ]

    async def others_who_may(self, uid: str, permission: Permission) -> bool:
        """Whether somebody else on our team can do this. Who cannot sign in any more does not count."""
        return any(p["uid"] != uid and _may(p, permission) for p in await self._team())

    async def _team(self) -> list[dict[str, Any]]:
        """As the sign-in service has it now."""
        docs = await self.repos.store.query("users", where=[("staff", "==", True)], limit=500)
        people = await _all(self.identity.person(str(d["uid"])) for d in docs)
        members = [
            {**person, "seen_at": doc.get("seen_at")}
            for doc, person in zip(docs, people, strict=True)
            if person is not None and STAFF & set(person["roles"])
        ]
        return sorted(members, key=lambda p: (p["name"] or p["email"] or "").casefold())

    async def find(self, principal: Principal, data: EmailInput) -> dict[str, Any]:
        """Somebody who is to get a role: they have made an account at yummy247.com with this address."""
        require(principal, Permission.USERS_MANAGE_ROLES)
        person = await self.identity.person_by_email(data.email.strip().lower())
        if person is None:
            raise NotFound("Nobody has an account with this address yet. They sign up at yummy247.com first.")
        return person

    async def set_staff_roles(self, principal: Principal, uid: str, data: StaffRolesInput) -> dict[str, Any]:
        """Their roles on our team. What they are as a customer, a rider or on a shop's team stays as it is."""
        require(principal, Permission.USERS_MANAGE_ROLES)
        if others := {r.value for r in data.roles} - STAFF:
            raise ValidationFailed(f"Not a role on our team: {', '.join(sorted(others))}")
        person = await self.identity.person(uid)
        if person is None:
            raise NotFound("This account does not exist any more")
        kept = [r for r in person["roles"] if r not in STAFF]
        await self.admin.set_roles(
            principal,
            uid,
            RolesInput(
                roles=[Role(r) for r in kept] + data.roles, restaurant_roles=person["restaurant_roles"]
            ),
        )
        return {**person, "roles": sorted({*kept, *(r.value for r in data.roles)})}

    # ============================================================================ a shop's people
    async def at_shop(self, principal: Principal, shop_id: str) -> list[dict[str, Any]]:
        """Who can open this shop on the shops' website, as the sign-in service has it now."""
        require(principal, Permission.USERS_MANAGE_ROLES)
        shop = await self.repos.restaurants.get(shop_id)
        if shop is None:
            raise NotFound("Shop not found")
        known = {shop.owner_uid, *await self.notifier.known_at(shop_id)} - {None}
        people = await _all(self.identity.person(str(uid)) for uid in known)
        there = [_at(person, shop_id) for person in people if person is not None]
        return sorted(
            (p for p in there if p["role"]), key=lambda p: (p["name"] or p["email"] or "").casefold()
        )

    async def set_role_at_shop(
        self, principal: Principal, shop_id: str, uid: str, data: ShopRoleInput
    ) -> dict[str, Any]:
        """What somebody is at one shop. At other shops, as a customer, a rider or on our team they stay what they are."""
        require(principal, Permission.USERS_MANAGE_ROLES)
        if await self.repos.restaurants.get(shop_id) is None:
            raise NotFound("Shop not found")
        person = await self.identity.person(uid)
        if person is None:
            raise NotFound("This account does not exist any more")
        shops = {shop: role for shop, role in person["restaurant_roles"].items() if shop != shop_id}
        if data.role is not None:
            shops[shop_id] = data.role
        roles = {r for r in person["roles"] if r not in AT_A_SHOP} | {
            f"restaurant_{r}" for r in shops.values()
        }
        await self.admin.set_roles(
            principal, uid, RolesInput(roles=[Role(r) for r in sorted(roles)], restaurant_roles=shops)
        )
        return _at({**person, "restaurant_roles": shops}, shop_id)


def _at(person: Mapping[str, Any], shop_id: str) -> dict[str, Any]:
    shown = ("uid", "name", "email", "email_verified", "disabled")
    return {**{key: person[key] for key in shown}, "role": person["restaurant_roles"].get(shop_id)}


async def _all(calls: Iterable[Awaitable[Any]]) -> list[Any]:
    return list(await asyncio.gather(*calls))


def _row(profile: CustomerProfile) -> dict[str, Any]:
    return {
        "uid": profile.uid,
        "name": profile.display_name,
        "phone": profile.phone,
        "email": profile.email,
        "since": profile.created_at,
    }


def _number_in(orders: Iterable[Order]) -> str | None:
    return next((o.customer_phone for o in orders if o.customer_phone), None)


def _row_of_nobody(uid: str) -> dict[str, Any]:
    """All we know is that they are blocked: their account is deleted."""
    return {"uid": uid, "name": None, "phone": None, "email": None, "since": None}


def _row_of_order(order: Order) -> dict[str, Any]:
    return {
        "uid": order.customer_id,
        "name": order.customer_name,
        "phone": order.customer_phone,
        "email": None,
        "since": None,
    }
