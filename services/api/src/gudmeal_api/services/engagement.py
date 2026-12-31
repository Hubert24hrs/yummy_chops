"""Customer profiles & addresses, onboarding applications, reviews and the meal planner."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, model_validator

from ..domain.geo import GeoPoint, geohash_encode
from ..domain.hours import OpeningHours
from ..domain.meal_planner import PlannerRequest, PlannerResult, plan_meals
from ..domain.models import (
    Application,
    CustomerProfile,
    DeliveryAddress,
    IfUnavailable,
    MenuCategory,
    Order,
    PlainText,
    Restaurant,
    RestaurantStatus,
    Review,
    RiderProfile,
    RiderStatus,
    SavedAddress,
    VehicleType,
    Vertical,
)
from ..domain.money import format_naira
from ..domain.notices import Notice, PhoneApp
from ..domain.order_state import ACTIVE_FULFILMENT, ActorType, OrderStatus
from ..domain.people import first_profile, search_names
from ..domain.support import without_person
from ..domain.wording import CARE_EMAIL, OWN_REASONS
from ..errors import Conflict, InvalidTransition, NotFound, ValidationFailed
from ..ledger.audit import AuditLog
from ..ledger.idempotency import IdempotencyService
from ..repositories import Repositories, Transaction, to_doc
from ..security.rbac import Permission, Principal, Role, require
from .blocks import Blocks
from .business import BranchInput, BusinessService
from .catalog import slugify
from .infra import Emitter, IdentityAdmin
from .notices import Notifier
from .orders import OrderService
from .payments import ENDED_REFUNDS, PaymentService
from .proofs import Proofs
from .quotes import QuoteService
from .rider_kyc import RiderKycService
from .support import SupportService
from .whatsapp import WhatsAppService

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(UTC)


# ================================================================================================
# Profiles
# ================================================================================================


class NoticeChoicesUpdate(BaseModel):
    rewards: bool | None = None
    email: bool | None = None
    sms: bool | None = None
    whatsapp: bool | None = None


class ProfileUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=80)
    dietary: list[str] | None = Field(default=None, max_length=10)
    allergens: list[str] | None = Field(default=None, max_length=15)
    favourite_cuisines: list[str] | None = Field(default=None, max_length=15)
    personalisation_consent: bool | None = None
    marketing_consent: bool | None = None
    if_unavailable: IfUnavailable | None = None  # when something is sold out after they ordered
    notices: NoticeChoicesUpdate | None = None  # only the ones that change


DELETED_NAME = "Deleted customer"
REMOVED = "Removed"
REMOVED_PHONE = "0000000"  # passes the phone pattern of parcel and waybill parties; reaches no one

# An order in one of these states is not finished: the shop, the rider or support may still need to reach the
# customer, or money may still move. (Delivered orders complete by themselves shortly afterwards.)
UNFINISHED_ORDER_STATUSES: frozenset[OrderStatus] = ACTIVE_FULFILMENT | {
    OrderStatus.DELIVERED,
    OrderStatus.REFUND_PENDING,
    OrderStatus.DISPUTED,
}
# A payment started this recently may still go through, so the order counts as unfinished until then.
PAYMENT_GRACE = timedelta(hours=2)
#: How a refund ends. Until then we may still have to ask where the money should go.
NOTHING_OWED = frozenset({"succeeded", *ENDED_REFUNDS})


def _round_pin(location: Any) -> dict[str, Any] | None:
    """A delivery pin rounded to about 1 km: enough for the accounts (which area an order went to), no longer
    the person's door."""
    if not isinstance(location, dict) or "lat" not in location or "lng" not in location:
        return location
    return {**location, "lat": round(float(location["lat"]), 2), "lng": round(float(location["lng"]), 2)}


def _scrub_address(address: Any) -> Any:
    if not isinstance(address, dict):
        return address
    return {
        **address,
        "label": None,
        "line1": REMOVED,
        "area": None,
        "estate": None,
        "building": None,
        "gate": None,
        "instructions": None,
        "contact_phone": None,
        "place_id": None,
        "location": _round_pin(address.get("location")),
    }


def _scrub_change(change: dict[str, Any]) -> dict[str, Any]:
    """Something that was sold out, and what came instead (ADR-0046)."""
    offer = change.get("replacement")
    return {
        **change,
        "allergies": [],
        "note": None,
        "replacement": {**offer, "notes": None} if offer else None,
    }


def _who_they_are(
    principal: Principal,
    profile: CustomerProfile | None,
    addresses: Sequence[SavedAddress],
    orders: Sequence[Order],
) -> tuple[list[str | None], list[str | None]]:
    """Every name and door we know of somebody and of the people they sent things to: to look for in what others wrote."""
    names: list[str | None] = [principal.name, profile.display_name if profile else None]
    places: list[str | None] = []
    for home in [*addresses, *(o.delivery_address for o in orders if o.delivery_address)]:
        places += [home.line1, home.estate, home.building]
    for order in orders:
        names.append(order.customer_name)
        stops = [order.parcel.pickup, order.parcel.dropoff] if order.parcel else []
        stops += [order.waybill.sender, order.waybill.recipient] if order.waybill else []
        for stop in stops:
            names.append(stop.name)
            places.append(stop.line1)
    return names, places


def _scrub_party(party: Any) -> Any:
    """A parcel stop or waybill party: name, phone and street go; the city stays."""
    if not isinstance(party, dict):
        return party
    out = {**party, "name": REMOVED, "phone": REMOVED_PHONE, "instructions": None}
    if party.get("line1") is not None:
        out["line1"] = REMOVED
    if "area" in party:
        out["area"] = None
    if party.get("location") is not None:
        out["location"] = _round_pin(party.get("location"))
    return out


class ProfileService:
    def __init__(
        self,
        repos: Repositories,
        *,
        identity: IdentityAdmin | None = None,
        audit: AuditLog | None = None,
        notifier: Notifier | None = None,
        support: SupportService,
        proofs: Proofs,
        payments: PaymentService,
        blocks: Blocks,
        whatsapp: WhatsAppService,
        idempotency: IdempotencyService,
        emitter: Emitter,
    ) -> None:
        self.repos = repos
        self.identity = identity
        self.audit = audit
        self.notifier = notifier or Notifier(repos)
        self.support = support
        self.proofs = proofs
        self.payments = payments
        self.blocks = blocks
        self.whatsapp = whatsapp
        self.idempotency = idempotency
        self.emitter = emitter

    async def get(self, principal: Principal) -> CustomerProfile:
        doc = await self.repos.store.get(self.repos.customers.path(principal.uid))
        if doc is None:
            doc = first_profile(principal.uid, principal.name, principal.phone, principal.email, utcnow())
            await self.repos.store.set(self.repos.customers.path(principal.uid), to_doc(doc))
            return self.repos.customers.parse(doc)
        profile = self.repos.customers.parse(doc)
        # Our team finds people by these. The number and the address are the ones they sign in with now.
        now = {k: v for k, v in (("phone", principal.phone), ("email", principal.email)) if v}
        news = {k: v for k, v in now.items() if v != getattr(profile, k)}
        missing = {} if "search_names" in doc else {"search_names": search_names(profile.display_name)}
        if news or missing:
            await self.repos.customers.update(principal.uid, {**news, **missing})
        return profile.model_copy(update=news)

    async def _save(self, profile: CustomerProfile) -> None:
        await self.repos.store.set(
            self.repos.customers.path(profile.uid),
            {**to_doc(profile), "search_names": search_names(profile.display_name)},
        )

    async def update(self, principal: Principal, data: ProfileUpdate) -> CustomerProfile:
        profile = await self.get(principal)
        changes = {
            k: ([s.strip().lower() for s in v] if isinstance(v, list) else v)
            for k, v in data.model_dump(exclude_unset=True).items()
            if v is not None or k == "display_name"  # only the name can be cleared
        }
        if data.notices is not None:
            chosen = data.notices.model_dump(exclude_none=True)
            changes["notices"] = profile.notices.model_dump() | chosen
        updated = CustomerProfile.model_validate({**profile.model_dump(), **changes, "updated_at": utcnow()})
        await self._save(updated)
        return updated

    async def toggle_favourite(
        self, principal: Principal, restaurant_id: str, favourite: bool
    ) -> CustomerProfile:
        profile = await self.get(principal)
        favs = [r for r in profile.favourite_restaurant_ids if r != restaurant_id]
        if favourite:
            if await self.repos.restaurants.get(restaurant_id) is None:
                raise NotFound("We don't know this shop")
            favs.insert(0, restaurant_id)
        await self.repos.customers.update(principal.uid, {"favourite_restaurant_ids": favs[:100]})
        return profile.model_copy(update={"favourite_restaurant_ids": favs[:100]})

    async def addresses(self, principal: Principal) -> list[SavedAddress]:
        return await self.repos.list_addresses(principal.uid)

    async def save_address(
        self, principal: Principal, address: DeliveryAddress, address_id: str | None = None
    ) -> SavedAddress:
        existing = await self.repos.list_addresses(principal.uid)
        replacing = address_id is not None and any(a.id == address_id for a in existing)
        if not replacing and len(existing) >= 20:
            raise ValidationFailed("You can save up to 20 addresses")
        saved = SavedAddress(id=address_id or uuid.uuid4().hex[:16], **address.model_dump())
        await self.repos.save_address(principal.uid, saved)
        return saved

    async def delete_address(self, principal: Principal, address_id: str) -> None:
        await self.repos.delete_address(principal.uid, address_id)

    async def export(self, principal: Principal) -> dict[str, Any]:
        """NDPA data-subject access: what we hold about the customer in the app database, as they see it in the app. How we
        work, and what is about somebody else, is left out. (Orders, refunds and group orders: api/v1/customer.py.)"""
        uid = principal.uid
        reviews = await self.repos.reviews.find(where=[("customer_id", "==", uid)])
        membership, rewards = await self.repos.memberships.get(uid), await self.repos.rewards.get(uid)
        applications = await self.repos.applications.find(where=[("applicant_uid", "==", uid)])
        return {
            "profile": await self.get(principal),
            "addresses": await self.addresses(principal),
            "phones": [
                p.model_dump(mode="json", exclude={"id", "uid"})
                for p in await self.notifier.phones(uid, PhoneApp)
            ],
            "tickets": await self.support.mine(principal),
            "notices": await self.notifier.all_of(uid),
            "reviews": [r.model_dump(mode="json", exclude={"customer_id", "rider_id"}) for r in reviews],
            "plus": membership.model_dump(mode="json", include={"member_since", "paid_through", "periods"})
            if membership
            else None,
            "rewards": rewards.model_dump(mode="json", include={"points", "lifetime_points", "referral_code"})
            if rewards
            else None,
            "applications": [
                a.model_dump(mode="json", exclude={"applicant_uid", "decided_by"}) for a in applications
            ],
            "exported_at": utcnow(),
        }

    # ------------------------------------------------------------------ account deletion (ADR-0035)
    async def delete_account(self, principal: Principal) -> dict[str, Any]:
        """The customer deletes their own account. Refused (409) while something still ties them to the platform;
        otherwise their personal data is erased, orders and ledger rows stay (accounts and tax) without the
        contact details, and the sign-in account is removed last."""
        uid = principal.uid
        await self.assert_can_delete(principal)
        await self.whatsapp.unlink(principal)

        # First what was written about them, while we still know what to look for in it.
        orders = await self.repos.orders.find(where=[("customer_id", "==", uid)])
        addresses = await self.repos.list_addresses(uid)
        profile = await self.repos.customers.get(uid)
        clean = without_person(*_who_they_are(principal, profile, addresses, orders))
        tickets = await self.support.forget(uid, [o.id for o in orders], clean)
        await self.payments.forget(uid, clean)
        await self.blocks.forget(uid, clean)
        await self.idempotency.forget(uid, [o.id for o in orders])
        for order in orders:
            await self._scrub_history(order.id, clean)
        for review in await self.repos.reviews.find(where=[("customer_id", "==", uid)]):
            if review.comment:
                await self.repos.reviews.update(review.id, {"comment": clean(review.comment)[:1000]})

        for order in orders:
            await self.proofs.forget(order)
            await self._scrub_order(order.id, clean)
        group_orders = await self._scrub_group_orders(uid)
        await self._scrub_applications(uid)
        for quotes in (self.repos.quotes, self.repos.parcel_quotes, self.repos.waybill_quotes):
            for quote in await quotes.find(where=[("customer_id", "==", uid)]):
                await quotes.delete(quote.id)

        for address in addresses:
            await self.repos.delete_address(uid, address.id)
        receipts = await self.repos.store.query(f"customer_profiles/{uid}/receipts")
        for receipt in receipts:
            await self.repos.store.delete(f"customer_profiles/{uid}/receipts/{receipt['id']}")
        notes = await self.repos.notifications.find(where=[("recipient_uid", "==", uid)])
        for note in notes:
            await self.repos.notifications.delete(note.id)
        phones = await self.notifier.forget_phones(uid)
        # Profile (name, phone, email, favourites, diet) and the users doc (roles).
        await self.repos.customers.delete(uid)
        await self.repos.store.delete(f"users/{uid}")

        summary = {
            "orders_kept_without_contact_details": len(orders),
            "group_orders_scrubbed": group_orders,
            "addresses_deleted": len(addresses),
            "receipts_deleted": len(receipts),
            "notifications_deleted": len(notes),
            "phones_deleted": phones,
            "tickets_kept_without_what_they_wrote": tickets,
        }
        if self.audit is not None:
            await self.audit.record(
                actor_id=uid,
                actor_roles=sorted(principal.roles),
                action="account.deleted",
                resource_type="customer",
                resource_id=uid,
                details=summary,
            )
        await self.emitter.emit("account.deleted", {"uid": uid})  # their chats with Yummy go too
        if self.identity is not None:
            await self.identity.delete_user(uid)
        return {"deleted": True, **summary}

    async def assert_can_delete(self, principal: Principal) -> None:
        uid = principal.uid
        if await self._has_work_role(principal):
            raise Conflict(
                "This account also works on Yummy Chops (as a rider, at a shop or on the team), so it cannot be "
                f"deleted from the app. Please contact {CARE_EMAIL} and we will close it for you."
            )
        now = utcnow()

        def goes_on(order: Order) -> bool:
            paying = order.status == OrderStatus.PENDING_PAYMENT and order.updated_at > now - PAYMENT_GRACE
            return paying or order.status in UNFINISHED_ORDER_STATUSES

        for order in await self.repos.orders.find(where=[("customer_id", "==", uid)]):
            if goes_on(order):
                raise Conflict(
                    f"You have an order that is not finished yet (order {order.short_code}). Please wait until "
                    "it is delivered, completed or cancelled, then delete your account."
                )
        groups = await self.repos.group_orders.find(where=[("member_uids", "array_contains", uid)])
        if any(g.status in ("open", "locked") for g in groups):
            raise Conflict(
                "You are in a group order that is still open. Leave it or let it finish, then delete your account."
            )
        shared = await self.repos.orders.get_many([g.order_id for g in groups if g.order_id])
        if any(map(goes_on, shared.values())):
            raise Conflict(
                "You are in a group order that is not finished yet. Please wait until it is delivered, completed or "
                "cancelled, then delete your account."
            )
        if await self.payments.checkout_open(uid, now - PAYMENT_GRACE):
            raise Conflict(
                "You opened a payment page a short while ago, and the payment may still arrive. Please try again in two hours."
            )
        await self._assert_nothing_owed(uid)
        pending = await self.repos.applications.find(where=[("applicant_uid", "==", uid)])
        if any(a.status in ("submitted", "in_review") for a in pending):
            raise Conflict(
                "You have an application to ride or sell on Yummy Chops that is still being reviewed. Please "
                f"contact {CARE_EMAIL} to withdraw it and close your account."
            )

    async def _assert_nothing_owed(self, uid: str) -> None:
        """Afterwards there is nobody left to ask where the money should go."""
        waiting = [r for r in await self.payments.refunds_to(uid) if r["status"] not in NOTHING_OWED]
        if not waiting:
            return
        refund = next((r for r in waiting if r["status"] == "needs_attention"), waiting[0])
        order = await self.repos.orders.get(refund["order_id"]) if refund["order_id"] else None
        what = f"Your refund of {format_naira(refund['amount_kobo'])}"
        what += f" for order {order.short_code}" if order else ""
        how = "add your bank account on the order's page" if order else "tell us your bank account under Help"
        raise Conflict(
            f"{what} needs your bank details. Please {how}. Once the money is there you can delete your account."
            if refund["status"] == "needs_attention"
            else f"{what} is not finished yet. Once the money is there you can delete your account."
        )

    async def _has_work_role(self, principal: Principal) -> bool:
        uid = principal.uid
        if set(principal.roles) - {Role.CUSTOMER.value} or principal.restaurant_roles:
            return True
        if self.identity is not None:  # the token may be older than a role given since
            try:
                claims = await self.identity.get_claims(uid)
            except Exception:
                claims = {}
            roles = claims.get("roles") if isinstance(claims.get("roles"), list) else []
            if set(roles) - {Role.CUSTOMER.value} or claims.get("restaurant_roles"):
                return True
        if await self.repos.riders.get(uid) is not None:
            return True
        return bool(await self.repos.businesses.find(where=[("owner_uid", "==", uid)], limit=1))

    async def _scrub_history(self, order_id: str, clean: Callable[[str], str]) -> None:
        """What people wrote along the way: the customer's own words go, the others' lose them."""
        for event in await self.repos.order_events.find(where=[("order_id", "==", order_id)]):
            fields: dict[str, Any] = {}
            if event.reason:
                words = None if event.actor_type == ActorType.CUSTOMER else clean(event.reason)
                if words != event.reason:
                    fields["reason"] = words
            sure = event.metadata.get("confirmation")  # how our team knew that the order had arrived
            if isinstance(sure, dict) and sure.get("note"):
                fields["metadata.confirmation.note"] = clean(sure["note"])
            if fields:
                await self.repos.order_events.update(event.id, fields)

    async def _scrub_order(self, order_id: str, clean: Callable[[str], str]) -> None:
        """Contact details off a finished order, and what they wrote and are allergic to. Status, money, things and
        version stay as they are: this is not a status change, and the ledger never sees it."""
        doc = await self.repos.store.get(f"orders/{order_id}")
        if doc is None:
            return
        fields: dict[str, Any] = {"customer_name": None, "customer_phone": None}
        if (why := doc.get("cancellation_reason")) and why not in OWN_REASONS:
            fields["cancellation_reason"] = None if doc.get("cancelled_by") == "customer" else clean(why)
        if doc.get("not_counted"):
            note = doc["not_counted"]
            fields["not_counted"] = {**note, "reason": clean(note["reason"])[:500]}
        if doc.get("lines"):
            fields["lines"] = [{**line, "notes": None} for line in doc["lines"]]
        if doc.get("changes"):
            fields["changes"] = [_scrub_change(change) for change in doc["changes"]]
        if doc.get("delivery_address"):
            fields["delivery_address"] = _scrub_address(doc["delivery_address"])
        if isinstance(doc.get("parcel"), dict):
            parcel = doc["parcel"]
            fields["parcel"] = {
                **parcel,
                "pickup": _scrub_party(parcel.get("pickup")),
                "dropoff": _scrub_party(parcel.get("dropoff")),
            }
            if (
                doc.get("leg_kind") != "last_mile"
            ):  # it was collected at a door; the last leg starts at our hub
                fields["restaurant_address"] = ""
                fields["restaurant_location"] = _round_pin(doc.get("restaurant_location"))
            if not doc.get("leg_of"):
                fields["restaurant_name"] = "Package"  # it said whose
            for job in await self.repos.assignments.find(where=[("order_id", "==", order_id)]):
                await self.repos.assignments.update(job.id, {"pickup": _round_pin(to_doc(job.pickup))})
        if isinstance(doc.get("waybill"), dict):
            waybill = doc["waybill"]
            fields["waybill"] = {
                **waybill,
                "sender": _scrub_party(waybill.get("sender")),
                "recipient": _scrub_party(waybill.get("recipient")),
            }
        await self.repos.orders.update(order_id, fields)
        await self.repos.store.delete(self.repos.codes_path(order_id))

    async def _scrub_applications(self, uid: str) -> None:
        """To ride or to sell with us. An open one keeps the account, so these were turned down."""
        for application in await self.repos.applications.find(where=[("applicant_uid", "==", uid)]):
            kept = {
                k: v for k, v in application.data.items() if k in ("business_name", "vertical", "vehicle")
            }
            name = "full_name" if application.type == "rider" else "contact_name"
            await self.repos.applications.update(
                application.id, {"data": {**kept, name: DELETED_NAME}, "document_paths": []}
            )

    async def _scrub_group_orders(self, uid: str) -> int:
        groups = await self.repos.group_orders.find(where=[("member_uids", "array_contains", uid)])
        for g in groups:
            fields: dict[str, Any] = {
                "members": [
                    {**to_doc(m), "name": DELETED_NAME} if m.uid == uid else to_doc(m) for m in g.members
                ],
                "shares": [
                    {**to_doc(s), "name": DELETED_NAME} if s.uid == uid else to_doc(s) for s in g.shares
                ],
                "lines": [
                    {**to_doc(ln), "notes": None} if ln.member_uid == uid else to_doc(ln) for ln in g.lines
                ],
            }
            if g.host_uid == uid:
                fields["host_name"] = DELETED_NAME
                if g.delivery_address is not None:
                    fields["delivery_address"] = _scrub_address(to_doc(g.delivery_address))
            await self.repos.group_orders.update(g.id, fields)
            order = await self.repos.store.get(f"orders/{g.order_id}") if g.order_id else None
            if order:
                lines = [
                    {**ln, "notes": None} if ln.get("member_uid") == uid else ln for ln in order["lines"]
                ]
                changes = [
                    _scrub_change(c) if c.get("member_uid") == uid else c for c in order.get("changes") or []
                ]
                await self.repos.orders.update(order["id"], {"lines": lines, "changes": changes})
        return len(groups)


# ================================================================================================
# Applications (restaurant / rider onboarding)
# ================================================================================================


#: The first shelf a new shop gets, by kind of business; the owner renames or adds more in the partner dashboard.
FIRST_CATEGORY: dict[str, tuple[str, str]] = {
    "food": ("mains", "Mains"),
    "pharmacy": ("products", "Products"),
    "beauty": ("products", "Products"),
    "grocery": ("products", "Products"),
    "market": ("foodstuff", "Foodstuff"),
}


class RestaurantApplicationInput(BaseModel):
    """A business asks to sell on Yummy Chops: a restaurant or a shop of any kind (ADR-0025)."""

    business_name: PlainText = Field(min_length=2, max_length=80)
    #: The kind of business, which decides the service the shop appears under: a restaurant (Order Food), a pharmacy,
    #: a beauty & skin care shop, a supermarket or store (Shop & Groceries) or a market shopper (Buy Foodstuff).
    vertical: Literal["food", "pharmacy", "beauty", "grocery", "market"] = "food"
    #: Pharmacies only: the Pharmacists Council of Nigeria premises licence, checked before the shop goes live.
    pcn_licence_number: str | None = Field(default=None, min_length=4, max_length=30)
    cac_number: str = Field(min_length=4, max_length=20, description="Corporate Affairs Commission number")
    contact_name: PlainText = Field(min_length=2, max_length=80)
    contact_phone: str = Field(min_length=7, max_length=20)
    address: PlainText = Field(min_length=5, max_length=200)
    area: PlainText = Field(min_length=2, max_length=60)
    location: GeoPoint
    cuisines: list[str] = Field(min_length=1, max_length=8)
    #: The business's email (docs/adr/0028-business-branches-and-split-payments.md).
    email: str | None = Field(default=None, max_length=120)
    #: More branch addresses, besides the main one above: each becomes a branch selling the same menu.
    branches: list[BranchInput] = Field(default_factory=list, max_length=20)
    #: Bank details now come later, in the partner dashboard (they set up split payments); older apps still send them.
    bank_name: str | None = Field(default=None, max_length=60)
    bank_account_name: str | None = Field(default=None, max_length=80)
    bank_account_last4: str | None = Field(default=None, pattern=r"^\d{4}$")
    document_paths: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _pharmacies_give_their_licence(self) -> RestaurantApplicationInput:
        if self.vertical == "pharmacy" and not self.pcn_licence_number:
            raise ValueError("A pharmacy needs its PCN premises licence number")
        return self


class RiderApplicationInput(BaseModel):
    """Rider sign-up: the ID card follows in the rider app (docs/adr/0039-riders-one-id-card.md)."""

    full_name: str = Field(min_length=2, max_length=80)
    phone: str = Field(min_length=7, max_length=20)  # the rider's WhatsApp number
    email: str | None = Field(default=None, max_length=120)
    residential_address: str | None = Field(default=None, max_length=200)
    vehicle: VehicleType = VehicleType.MOTORCYCLE
    plate_number: str | None = Field(default=None, max_length=20)
    licence_number: str | None = Field(default=None, max_length=30)
    city: str = "Lagos"
    document_paths: list[str] = Field(default_factory=list, max_length=10)


#: As long as a decision about an application takes at most. One that is older stopped on the way.
DECIDING = timedelta(minutes=2)


class ApplicationService:
    def __init__(
        self,
        repos: Repositories,
        identity: IdentityAdmin,
        audit: AuditLog,
        notifier: Notifier,
        kyc: RiderKycService | None = None,
        businesses: BusinessService | None = None,
    ) -> None:
        self.repos = repos
        self.identity = identity
        self.audit = audit
        self.notifier = notifier
        self.kyc = kyc
        self.businesses = businesses

    async def submit(
        self, principal: Principal, kind: Literal["restaurant", "rider"], data: BaseModel
    ) -> Application:
        open_apps = await self.repos.applications.find(
            where=[("applicant_uid", "==", principal.uid), ("type", "==", kind)], limit=10
        )
        if any(a.status in ("submitted", "in_review") for a in open_apps):
            raise Conflict("You already have an application under review")
        if kind == "rider":
            rider = await self.repos.riders.get(principal.uid)
            if rider is not None and rider.status == RiderStatus.ACTIVE:
                raise Conflict("You are a rider already. Sign in to Yummy Chops Rider with this account")
            if rider is not None and rider.status == RiderStatus.SUSPENDED:
                kyc = await self.repos.rider_kyc.get(principal.uid)
                if kyc is None or kyc.status != "rejected":  # who was only turned down may try again
                    raise Conflict("Your rider account is suspended. Please contact our support team")
        for path in getattr(data, "document_paths", []):
            if not path.startswith(f"applications/{principal.uid}/"):
                raise ValidationFailed("Documents must be uploaded to your own application folder")
        app = Application(
            id=uuid.uuid4().hex,
            type=kind,
            applicant_uid=principal.uid,
            data=to_doc(data),
            document_paths=getattr(data, "document_paths", []),
            submitted_at=utcnow(),
        )
        if kind == "rider" and self.kyc is not None and isinstance(data, RiderApplicationInput):
            # The new rider gets the rider app straight away, to send their ID card there (they cannot go online yet).
            # Before the application is saved: when this fails they can simply sign up again (it is safe to repeat),
            # instead of being told that they already have an application, with no rider app to use.
            await self.kyc.start(
                principal.uid,
                full_name=data.full_name,
                whatsapp_phone=data.phone,
                email=(data.email or principal.email or "").strip(),
                residential_address=(data.residential_address or "").strip(),
                vehicle=data.vehicle,
                plate_number=data.plate_number,
            )
        await self.repos.applications.create(app)
        return app

    async def mine(self, principal: Principal) -> list[Application]:
        return await self.repos.applications.find(where=[("applicant_uid", "==", principal.uid)], limit=20)

    async def list(self, principal: Principal, status: str | None, kind: str | None) -> list[Application]:
        require(principal, Permission.APPLICATIONS_REVIEW)
        where: list[Any] = []
        if status:
            where.append(("status", "==", status))
        if kind:
            where.append(("type", "==", kind))
        apps = await self.repos.applications.find(where=where, limit=200)
        return sorted(apps, key=lambda a: a.submitted_at, reverse=True)

    async def decide(
        self, principal: Principal, application_id: str, *, approve: bool, reason: str | None
    ) -> Application:
        require(principal, Permission.APPLICATIONS_REVIEW)
        app = await self._take(application_id)
        try:
            entity_id = await self._carry_out(app, reviewer_uid=principal.uid, approve=approve, reason=reason)
        except Exception:
            await self.repos.applications.update(app.id, {"deciding_since": None})
            raise
        decided = app.model_copy(
            update={
                "status": "approved" if approve else "rejected",
                "decided_at": utcnow(),
                "decided_by": principal.uid,
                "decision_reason": reason,
                "created_entity_id": entity_id,
            }
        )
        await self.repos.applications.save(decided)
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action=f"application.{'approved' if approve else 'rejected'}",
            resource_type="application",
            resource_id=app.id,
            details={"type": app.type, "entity_id": entity_id, "reason": reason},
        )
        title, body = self._news(app, approve=approve)
        await self.notifier.notify_user(
            app.applicant_uid, title, body, {"application_id": app.id}, kind=Notice.APPLICATION
        )
        return decided

    def _news(self, app: Application, *, approve: bool) -> tuple[str, str]:
        """What the applicant reads. A shop learns where it goes on, and that a phone number alone does not open it."""
        if app.type != "restaurant":
            return "Application update", f"Your rider application was {'' if approve else 'not '}approved"
        name = app.data.get("business_name") or "Your business"
        if not approve:
            return "Application update", f"Your application for {name} was not approved"
        site = urlsplit(self.notifier.partner_url).netloc
        return "Your business is approved", (
            f"Sign in at {site} with the Google account or the email address and password that you use here. "
            f"Add the menu of {name} there and open for orders."
        )

    async def _take(self, application_id: str) -> Application:
        """One decision at a time: two people, or two quick presses, would make two shops out of one application."""
        now, path = utcnow(), self.repos.applications.path(application_id)

        async def fn(tx: Transaction) -> Application:
            doc = await tx.get(path)
            if doc is None:
                raise NotFound("Application not found")
            app = Application.model_validate(doc)
            if app.status not in ("submitted", "in_review"):
                done = "approved" if app.status == "approved" else "turned down"
                raise InvalidTransition(f"This application is already {done}")
            if app.deciding_since is not None and now - app.deciding_since < DECIDING:
                raise Conflict(
                    "Somebody is deciding about this application right now. Look again in a moment."
                )
            tx.update(path, {"deciding_since": now})
            return app

        return await self.repos.store.run_transaction(fn)

    async def _carry_out(
        self, app: Application, *, reviewer_uid: str, approve: bool, reason: str | None
    ) -> str | None:
        """Safe to repeat: after a stop on the way, the next press goes on with the same shop. The shop or rider."""
        if app.type == "rider" and self.kyc is not None:
            # Riders are verified on their ID card: approving needs it sent; turning down stops them going online.
            if approve:
                return await self.kyc.verify(app.applicant_uid, reviewer_uid=reviewer_uid, note=reason)
            await self.kyc.reject(app.applicant_uid, reviewer_uid=reviewer_uid, note=reason)
            return None
        if not approve:
            return None
        return await (self._approve_restaurant(app) if app.type == "restaurant" else self._approve_rider(app))

    async def _approve_restaurant(self, app: Application) -> str:
        rid = app.id[:20]
        restaurant = await self.repos.restaurants.get(rid)
        if restaurant is None:
            restaurant = await self._open_shop(app, rid)
        d = app.data
        if self.businesses is not None:
            # A business with its unique ID and every branch it signed up with (the owner manages them all).
            await self.businesses.create(
                owner_uid=app.applicant_uid,
                main=restaurant,
                email=d.get("email"),
                branches=[BranchInput.model_validate(b) for b in d.get("branches") or []],
            )
            return rid
        claims = await self.identity.get_claims(app.applicant_uid)
        roles = set(claims.get("roles", [])) | {Role.RESTAURANT_OWNER.value}
        restaurant_roles = {**claims.get("restaurant_roles", {}), rid: "owner"}
        await self.identity.set_claims(app.applicant_uid, sorted(roles), restaurant_roles)
        return rid

    async def _open_shop(self, app: Application, rid: str) -> Restaurant:
        d = app.data
        location = GeoPoint.model_validate(d["location"])
        vertical = Vertical(d.get("vertical", "food"))
        zone = (await self.repos.get_pricing_config()).zone_for(location)
        restaurant = Restaurant(
            id=rid,
            vertical=vertical,
            city=zone.city if zone else "lagos",  # the city of the delivery zone it is in
            name=d["business_name"],
            slug=f"{slugify(d['business_name'])}-{rid[:4]}",
            cuisines=d.get("cuisines", []),
            location=location,
            geohash=geohash_encode(location.lat, location.lng, 9),
            address=d["address"],
            area=d.get("area", ""),
            status=RestaurantStatus.PENDING,  # hidden until it has a menu and opens for orders
            is_accepting_orders=False,
            opening_hours=OpeningHours.every_day("09:00", "21:00"),
            owner_uid=app.applicant_uid,
            phone=d.get("contact_phone"),
            created_at=utcnow(),
        )
        shelf_id, shelf_name = FIRST_CATEGORY.get(vertical.value, FIRST_CATEGORY["food"])
        await self.repos.set_menu_categories(rid, [MenuCategory(id=shelf_id, name=shelf_name, position=0)])
        await self.repos.restaurants.create(restaurant)  # last: whoever finds the shop finds its menu
        return restaurant

    async def _approve_rider(self, app: Application) -> str:
        d = app.data
        profile = RiderProfile(
            uid=app.applicant_uid,
            name=d["full_name"],
            phone=d.get("phone"),
            vehicle=VehicleType(d["vehicle"]),
            plate_number=d.get("plate_number"),
            status=RiderStatus.ACTIVE,
            created_at=utcnow(),
        )
        await self.repos.riders.save(profile)
        claims = await self.identity.get_claims(app.applicant_uid)
        roles = set(claims.get("roles", [])) | {Role.RIDER.value}
        await self.identity.set_claims(app.applicant_uid, sorted(roles), claims.get("restaurant_roles", {}))
        return app.applicant_uid


# ================================================================================================
# Reviews
# ================================================================================================


class ReviewInput(BaseModel):
    food_rating: int = Field(ge=1, le=5)
    delivery_rating: int | None = Field(default=None, ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)


def with_stars(profile: dict[str, Any], stars: int) -> dict[str, Any]:
    """One more rating. All stars are kept as a sum: worked out from the rounded average, a new rating would change
    nothing any more once there are many. The sum only counts while it fits the average: a version that does not know
    it may have added ratings."""
    count, average = int(profile.get("rating_count") or 0), float(profile.get("rating") or 0)
    before = profile.get("rating_sum")
    if before is None or not count or round(int(before) / count, 2) != average:
        before = round(average * count)
    total = int(before) + stars
    return {"rating": round(total / (count + 1), 2), "rating_count": count + 1, "rating_sum": total}


class ReviewService:
    def __init__(self, repos: Repositories, orders: OrderService) -> None:
        self.repos = repos
        self.orders = orders

    async def create(self, principal: Principal, order_id: str, data: ReviewInput) -> Review:
        order = await self.orders.get(order_id)
        if order.customer_id != principal.uid:
            raise NotFound("Order not found")
        if order.status not in (OrderStatus.COMPLETED, OrderStatus.PARTIALLY_REFUNDED):
            raise InvalidTransition("You can review an order once it is completed")
        review = Review(
            id=order_id,
            order_id=order_id,
            restaurant_id=order.restaurant_id,
            customer_id=principal.uid,
            rider_id=order.rider_id,
            created_at=utcnow(),
            **data.model_dump(),
        )

        async def fn(tx: Transaction) -> None:
            if await tx.get(f"reviews/{order_id}") is not None:
                raise Conflict("You have already reviewed this order")
            rdoc = await tx.get(f"restaurant_profiles/{order.restaurant_id}")
            rider_doc = await tx.get(f"rider_profiles/{order.rider_id}") if order.rider_id else None
            tx.create(f"reviews/{order_id}", to_doc(review))
            tx.update(f"orders/{order_id}", {"reviewed": True})
            if rdoc is not None:
                tx.update(f"restaurant_profiles/{order.restaurant_id}", with_stars(rdoc, data.food_rating))
            if rider_doc is not None and data.delivery_rating:
                tx.update(f"rider_profiles/{order.rider_id}", with_stars(rider_doc, data.delivery_rating))

        await self.repos.store.run_transaction(fn)
        return review

    async def for_restaurant(self, restaurant_id: str, limit: int = 20) -> list[Review]:
        reviews = await self.repos.reviews.find(
            where=[("restaurant_id", "==", restaurant_id)],
            order_by=[("created_at", "desc")],
            limit=min(limit, 50),
        )
        return [
            r.model_copy(update={"customer_id": "hidden", "order_id": "hidden", "rider_id": None})
            for r in reviews
        ]


# ================================================================================================
# Meal planner (AI "₦10,000 for two before 8pm")
# ================================================================================================


class MealPlanInput(BaseModel):
    budget_kobo: int = Field(gt=0, le=100_000_000)
    party_size: int = Field(default=1, ge=1, le=20)
    location: GeoPoint
    deliver_by: datetime | None = None
    dietary: list[str] = Field(default_factory=list, max_length=5)
    exclude_allergens: list[str] = Field(default_factory=list, max_length=10)
    cuisines: list[str] = Field(default_factory=list, max_length=5)
    include_drinks: bool = True
    max_options: int = Field(default=3, ge=1, le=5)


class MealPlanService:
    def __init__(self, repos: Repositories, quotes: QuoteService) -> None:
        self.repos = repos
        self.quotes = quotes

    async def plan(self, principal: Principal, data: MealPlanInput) -> PlannerResult:
        profile = await self.repos.customers.get(principal.uid)
        allergens = {a.lower() for a in data.exclude_allergens}
        dietary = {d.lower() for d in data.dietary}
        if profile:
            # What someone cannot eat is not a matter of personalisation: it always counts. A diet named for this
            # meal (cooking for a guest) goes before the saved one.
            allergens |= {a.lower() for a in profile.allergens}
            dietary = dietary or {d.lower() for d in profile.dietary}
        restaurants = await self.repos.restaurants.find(
            where=[("status", "==", RestaurantStatus.ACTIVE.value)]
        )
        catalog = []
        for r in restaurants:
            if r.vertical != Vertical.FOOD:  # a sack of rice from a store is no dinner for tonight
                continue
            items = await self.repos.list_items(r.menu_id)
            groups = await self.repos.list_option_groups(r.menu_id)
            catalog.append((r, items, groups))
        now, deliver_by = utcnow(), data.deliver_by
        if deliver_by is not None and deliver_by.tzinfo is None:
            deliver_by = deliver_by.replace(tzinfo=UTC)
        req = PlannerRequest(
            budget_kobo=data.budget_kobo,
            party_size=data.party_size,
            location=data.location,
            now=now,
            deliver_by=deliver_by,
            dietary=dietary,
            exclude_allergens=allergens,
            cuisines={c.lower() for c in data.cuisines},
            include_drinks=data.include_drinks,
            max_options=data.max_options,
        )
        cfg = await self.repos.get_pricing_config()
        plus = await self.quotes.plus_for(principal.uid, Vertical.FOOD.value, cfg, now)
        return plan_meals(req, catalog, cfg, plus=plus)
