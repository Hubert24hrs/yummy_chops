"""Customer profiles & addresses, onboarding applications, reviews, support tickets and the meal planner."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..domain.geo import GeoPoint, geohash_encode
from ..domain.hours import OpeningHours
from ..domain.meal_planner import PlannerRequest, PlannerResult, plan_meals
from ..domain.models import (
    REQUESTS,
    Application,
    CustomerProfile,
    DeliveryAddress,
    MenuCategory,
    PlainText,
    Restaurant,
    RestaurantStatus,
    Review,
    RiderProfile,
    RiderStatus,
    SavedAddress,
    SupportTicket,
    TicketCategory,
    VehicleType,
    Vertical,
)
from ..domain.notices import Notice, PhoneApp
from ..domain.order_state import ACTIVE_FULFILMENT, ActorType, OrderStatus
from ..errors import Conflict, InvalidTransition, NotFound, ValidationFailed
from ..ledger.audit import AuditLog
from ..logging_setup import log_event
from ..repositories import Repositories, Transaction, to_doc
from ..security.rbac import Permission, Principal, Role, require
from .business import BranchInput, BusinessService
from .catalog import slugify
from .infra import IdentityAdmin
from .notices import Notifier
from .orders import OrderService, refund_meta
from .rider_kyc import RiderKycService

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(UTC)


# ================================================================================================
# Profiles
# ================================================================================================


class ProfileUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=80)
    dietary: list[str] | None = Field(default=None, max_length=10)
    allergens: list[str] | None = Field(default=None, max_length=15)
    favourite_cuisines: list[str] | None = Field(default=None, max_length=15)
    personalisation_consent: bool | None = None
    marketing_consent: bool | None = None


CARE_EMAIL = "customercare@yummy247.com"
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
        "instructions": None,
        "contact_phone": None,
        "place_id": None,
        "location": _round_pin(address.get("location")),
    }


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
    ) -> None:
        self.repos = repos
        self.identity = identity
        self.audit = audit
        self.notifier = notifier or Notifier(repos)

    async def get(self, principal: Principal) -> CustomerProfile:
        profile = await self.repos.customers.get(principal.uid)
        if profile is None:
            profile = CustomerProfile(
                uid=principal.uid,
                display_name=principal.name,
                phone=principal.phone,
                email=principal.email,
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            await self.repos.customers.save(profile)
        return profile

    async def update(self, principal: Principal, data: ProfileUpdate) -> CustomerProfile:
        profile = await self.get(principal)
        changes = {
            k: ([s.strip().lower() for s in v] if isinstance(v, list) else v)
            for k, v in data.model_dump(exclude_unset=True).items()
            if v is not None or k == "display_name"  # only the name can be cleared
        }
        updated = profile.model_copy(update={**changes, "updated_at": utcnow()})
        await self.repos.customers.save(CustomerProfile.model_validate(updated.model_dump()))
        return updated

    async def toggle_favourite(
        self, principal: Principal, restaurant_id: str, favourite: bool
    ) -> CustomerProfile:
        profile = await self.get(principal)
        favs = [r for r in profile.favourite_restaurant_ids if r != restaurant_id]
        if favourite:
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

    async def export(self, principal: Principal, orders: OrderService) -> dict[str, Any]:
        """NDPA data-subject access: everything we hold about the customer in the app database."""
        return {
            "profile": await self.get(principal),
            "addresses": await self.addresses(principal),
            "phones": [
                p.model_dump(mode="json", exclude={"id", "uid"})
                for p in await self.notifier.phones(principal.uid, PhoneApp)
            ],
            "orders": await orders.list_for_customer(principal.uid, limit=100),
            "tickets": [
                t.model_dump(mode="json", include=OWN_TICKET)
                for t in await self.repos.tickets.find(where=[("opened_by", "==", principal.uid)], limit=100)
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

        orders = await self.repos.orders.find(where=[("customer_id", "==", uid)])
        for order in orders:
            await self._scrub_order(order.id)
        group_orders = await self._scrub_group_orders(uid)

        addresses = await self.repos.list_addresses(uid)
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
        for order in await self.repos.orders.find(where=[("customer_id", "==", uid)]):
            paying = order.status == OrderStatus.PENDING_PAYMENT and order.updated_at > now - PAYMENT_GRACE
            if order.status in UNFINISHED_ORDER_STATUSES or paying:
                raise Conflict(
                    f"You have an order that is not finished yet (order {order.short_code}). Please wait until "
                    "it is delivered, completed or cancelled, then delete your account."
                )
        groups = await self.repos.group_orders.find(where=[("member_uids", "array_contains", uid)])
        if any(g.status in ("open", "locked") for g in groups):
            raise Conflict(
                "You are in a group order that is still open. Leave it or let it finish, then delete your account."
            )
        pending = await self.repos.applications.find(where=[("applicant_uid", "==", uid)])
        if any(a.status in ("submitted", "in_review") for a in pending):
            raise Conflict(
                "You have an application to ride or sell on Yummy Chops that is still being reviewed. Please "
                f"contact {CARE_EMAIL} to withdraw it and close your account."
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

    async def _scrub_order(self, order_id: str) -> None:
        """Contact details off a finished order. Status, money, lines and version stay as they are: this is not a
        status change, and the ledger never sees it."""
        doc = await self.repos.store.get(f"orders/{order_id}")
        if doc is None:
            return
        fields: dict[str, Any] = {"customer_name": None, "customer_phone": None}
        if doc.get("delivery_address"):
            fields["delivery_address"] = _scrub_address(doc["delivery_address"])
        if isinstance(doc.get("parcel"), dict):
            parcel = doc["parcel"]
            fields["parcel"] = {
                **parcel,
                "pickup": _scrub_party(parcel.get("pickup")),
                "dropoff": _scrub_party(parcel.get("dropoff")),
            }
        if isinstance(doc.get("waybill"), dict):
            waybill = doc["waybill"]
            fields["waybill"] = {
                **waybill,
                "sender": _scrub_party(waybill.get("sender")),
                "recipient": _scrub_party(waybill.get("recipient")),
            }
        await self.repos.orders.update(order_id, fields)
        await self.repos.store.delete(self.repos.codes_path(order_id))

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
            }
            if g.host_uid == uid:
                fields["host_name"] = DELETED_NAME
                if g.delivery_address is not None:
                    fields["delivery_address"] = _scrub_address(to_doc(g.delivery_address))
            await self.repos.group_orders.update(g.id, fields)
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
        app = await self.repos.applications.get(application_id)
        if app is None:
            raise NotFound("Application not found")
        if app.status not in ("submitted", "in_review"):
            raise InvalidTransition(f"Application already {app.status}")
        entity_id: str | None = None
        if app.type == "rider" and self.kyc is not None:
            # Riders are verified on their ID card: approving needs it sent; turning down stops them going online.
            if approve:
                entity_id = await self.kyc.verify(app.applicant_uid, reviewer_uid=principal.uid, note=reason)
            else:
                await self.kyc.reject(app.applicant_uid, reviewer_uid=principal.uid, note=reason)
        elif approve:
            entity_id = await (
                self._approve_restaurant(app) if app.type == "restaurant" else self._approve_rider(app)
            )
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
        await self.notifier.notify_user(
            app.applicant_uid,
            "Application update",
            f"Your {app.type} application was {'approved' if approve else 'not approved'}",
            {"application_id": app.id},
            kind=Notice.APPLICATION,
        )
        return decided

    async def _approve_restaurant(self, app: Application) -> str:
        d = app.data
        rid = uuid.uuid4().hex[:20]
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
        await self.repos.restaurants.create(restaurant)
        shelf_id, shelf_name = FIRST_CATEGORY.get(vertical.value, FIRST_CATEGORY["food"])
        await self.repos.set_menu_categories(rid, [MenuCategory(id=shelf_id, name=shelf_name, position=0)])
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
                count = int(rdoc.get("rating_count", 0))
                avg = float(rdoc.get("rating", 0.0))
                tx.update(
                    f"restaurant_profiles/{order.restaurant_id}",
                    {
                        "rating": round((avg * count + data.food_rating) / (count + 1), 2),
                        "rating_count": count + 1,
                    },
                )
            if rider_doc is not None and data.delivery_rating:
                count = int(rider_doc.get("rating_count", 0))
                avg = float(rider_doc.get("rating", 5.0))
                tx.update(
                    f"rider_profiles/{order.rider_id}",
                    {
                        "rating": round((avg * count + data.delivery_rating) / (count + 1), 2),
                        "rating_count": count + 1,
                    },
                )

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
# Support
# ================================================================================================


class TicketInput(BaseModel):
    order_id: str | None = None
    category: TicketCategory
    description: str = Field(min_length=5, max_length=2000)
    missing_item_ids: list[str] = Field(default_factory=list, max_length=20)
    channel: Literal["app", "web", "ai_agent", "whatsapp"] = "app"

    @field_validator("category")
    @classmethod
    def _a_request(cls, value: str) -> str:
        if value not in REQUESTS:
            raise ValueError("Choose what your request is about")
        return value


class AnswerReport(BaseModel):
    """A customer flags something Yummy, the AI assistant, wrote, from the chat itself. Google Play asks every app with
    AI answers for a way to report an offensive one without leaving the app."""

    model_config = ConfigDict(str_strip_whitespace=True)
    reason: Literal["offensive", "wrong", "other"]
    answer: str = Field(min_length=1, max_length=20_000)
    question: str = Field(default="", max_length=20_000)  # what the customer had asked, if anything
    channel: Literal["app", "web"] = "app"


class TicketResolution(BaseModel):
    status: Literal["in_progress", "escalated", "resolved", "closed"]
    resolution: str | None = Field(default=None, max_length=2000)
    refund_amount_kobo: int | None = Field(default=None, gt=0)
    refund_liability: Literal["restaurant", "platform"] = "platform"


URGENT = {"rider", "payment"}

#: Tickets the team still has to do something about: the Support page opens on these.
ACTIVE_TICKETS = ("open", "escalated", "in_progress")


CLOSE_ACCOUNT = "[CLOSE ACCOUNT]"  # how the ticket of `request_closure` starts

#: Why a customer reports one of Yummy's answers, as the team reads it.
ANSWER_REASONS = {
    "offensive": "it is offensive or unsafe",
    "wrong": "it is wrong",
    "other": "something else is wrong with it",
}

# What the person who opened a ticket may see of it. Who handles it and how urgent the team finds it stay inside.
OWN_TICKET = {
    "id",
    "order_id",
    "category",
    "description",
    "status",
    "resolution",
    "created_at",
    "updated_at",
}

# What the customer (or rider) is told when the team moves their ticket on: title, and the text when staff wrote none.
TICKET_NEWS = {
    "in_progress": ("We're looking into your ticket", "Our team is working on it and will answer here."),
    "escalated": ("We're looking into your ticket", "A senior member of our team has your ticket now."),
    "resolved": ("Your ticket is resolved", "If something is still wrong, please open a new ticket."),
    "closed": ("Your ticket is closed", "If something is still wrong, please open a new ticket."),
}


class SupportService:
    def __init__(
        self, repos: Repositories, orders: OrderService, audit: AuditLog, notifier: Notifier
    ) -> None:
        self.repos = repos
        self.orders = orders
        self.audit = audit
        self.notifier = notifier

    async def open(self, principal: Principal, data: TicketInput) -> SupportTicket:
        if data.order_id:
            order = await self.orders.get_for(principal, data.order_id)
            item_ids = {ln.item_id for ln in order.lines}
            if any(i not in item_ids for i in data.missing_item_ids):
                raise ValidationFailed("Missing items must be part of the order")
        elif data.missing_item_ids:
            raise ValidationFailed("Missing items require an order")
        now = utcnow()
        ticket = SupportTicket(
            id=uuid.uuid4().hex,
            opened_by=principal.uid,
            order_id=data.order_id,
            category=data.category,
            description=data.description,
            missing_item_ids=data.missing_item_ids,
            channel=data.channel,
            priority="high" if data.category in URGENT else "normal",
            created_at=now,
            updated_at=now,
        )
        await self.repos.tickets.create(ticket)
        return ticket

    async def report_answer(self, principal: Principal, data: AnswerReport) -> dict[str, Any]:
        """One of Yummy's answers for a person to look at, with the question it answered."""

        def clip(text: str, most: int) -> str:
            text = " ".join(text.split())
            return text if len(text) <= most else f"{text[: most - 1]}…"

        asked = f"The customer asked: “{clip(data.question, 500)}”\n" if data.question else ""
        now = utcnow()
        ticket = SupportTicket(
            id=uuid.uuid4().hex,
            opened_by=principal.uid,
            category="ai_answer",
            description=f"Yummy's answer was reported: {ANSWER_REASONS[data.reason]}.\n{asked}"
            f"Yummy wrote: “{clip(data.answer, 1200)}”",
            channel=data.channel,
            priority="high" if data.reason == "offensive" else "normal",
            created_at=now,
            updated_at=now,
        )
        await self.repos.tickets.create(ticket)
        return ticket.model_dump(mode="json", include=OWN_TICKET)

    async def request_closure(self, principal: Principal) -> dict[str, Any]:
        """A rider, a shop or someone on the team asks for their account to be closed. They cannot delete it themselves:
        earnings, payouts and KYC files have to be settled first (ADR-0035). Asking twice makes one ticket."""
        uid = principal.uid
        mine = await self.repos.tickets.find(
            where=[("opened_by", "==", uid), ("category", "==", "account")], limit=50
        )
        asked = next(
            (t for t in mine if t.status in ACTIVE_TICKETS and t.description.startswith(CLOSE_ACCOUNT)), None
        )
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
            now = utcnow()
            asked = SupportTicket(
                id=uuid.uuid4().hex,
                opened_by=uid,
                category="account",
                description=f"{CLOSE_ACCOUNT} {name} asks for their {' and '.join(work) or 'customer'} account to be "
                f"closed and their details erased. Reach them at: {contact}.",
                priority="high",
                created_at=now,
                updated_at=now,
            )
            await self.repos.tickets.create(asked)
            await self.audit.record(
                actor_id=uid,
                actor_roles=principal.audit_roles(),
                action="account.closure_requested",
                resource_type="user",
                resource_id=uid,
                details={"ticket_id": asked.id},
            )
        return asked.model_dump(mode="json", include=OWN_TICKET)

    # ------------------------------------------------------------------ a rider's emergency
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
        ticket = SupportTicket(
            id=uuid.uuid4().hex,
            opened_by=principal.uid,
            order_id=rider.active_order_ids[0] if rider is not None and rider.active_order_ids else None,
            category="rider",
            description=f"[EMERGENCY] {description}",
            priority="urgent",
            channel="app",
            status="escalated",
            emergency=True,
            location=location,
            located_at=located_at,
            created_at=now,
            updated_at=now,
        )
        await self.repos.tickets.create(ticket)
        log_event(logger, "rider emergency", logging.CRITICAL, ticket_id=ticket.id, rider_id=principal.uid)
        return ticket.model_dump(mode="json", include=OWN_TICKET)

    async def emergency_location(self, principal: Principal, ticket_id: str, location: GeoPoint) -> None:
        """Where the rider is now: the alert goes out at once, and the position follows when the phone has it."""
        ticket = await self.repos.tickets.get(ticket_id)
        if ticket is None or not ticket.emergency or ticket.opened_by != principal.uid:
            raise NotFound("Alert not found")
        if ticket.status not in ACTIVE_TICKETS:
            raise InvalidTransition("This alert is closed; send a new one if you still need help")
        await self.repos.tickets.update(ticket_id, {"location": to_doc(location), "located_at": utcnow()})

    async def emergencies(self, principal: Principal) -> list[dict[str, Any]]:
        """Alerts still open, newest first, with everything needed to reach the rider."""
        require(principal, Permission.SUPPORT_MANAGE)
        tickets = await self.repos.tickets.find(
            where=[("emergency", "==", True), ("status", "in", list(ACTIVE_TICKETS))], limit=50
        )
        now = utcnow()
        alerts = []
        for t in sorted(tickets, key=lambda t: t.created_at, reverse=True):
            rider = await self.repos.riders.get(t.opened_by)
            alerts.append(
                {
                    "id": t.id,
                    "status": t.status,
                    "description": t.description.removeprefix("[EMERGENCY] "),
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

    async def mine(self, principal: Principal) -> list[dict[str, Any]]:
        tickets = await self.repos.tickets.find(where=[("opened_by", "==", principal.uid)], limit=50)
        newest_first = sorted(tickets, key=lambda t: t.created_at, reverse=True)
        return [t.model_dump(mode="json", include=OWN_TICKET) for t in newest_first if t.category in REQUESTS]

    async def _tell_opener(self, before: SupportTicket, ticket: SupportTicket) -> None:
        news = TICKET_NEWS.get(ticket.status)
        if news is None or (ticket.status, ticket.resolution) == (before.status, before.resolution):
            return
        title, otherwise = news
        data = {"ticket_id": ticket.id, **({"order_id": ticket.order_id} if ticket.order_id else {})}
        await self.notifier.notify_user(
            ticket.opened_by, title, (ticket.resolution or otherwise)[:300], data, kind=Notice.SUPPORT
        )

    async def list(self, principal: Principal, status: str | None = None) -> list[SupportTicket]:
        require(principal, Permission.SUPPORT_MANAGE)
        where: list[Any] = [
            ("category", "in", list(REQUESTS))
        ]  # alerts have their own page (services/watch.py)
        if status:
            where.append(
                ("status", "in", list(ACTIVE_TICKETS)) if status == "active" else ("status", "==", status)
            )
        tickets = await self.repos.tickets.find(where=where, limit=300)
        order = {"urgent": 0, "high": 1, "normal": 2, "low": 3}
        return sorted(tickets, key=lambda t: (order[t.priority], t.created_at))

    async def resolve(self, principal: Principal, ticket_id: str, data: TicketResolution) -> SupportTicket:
        require(principal, Permission.SUPPORT_MANAGE)
        ticket = await self.repos.tickets.get(ticket_id)
        if ticket is None or ticket.category not in REQUESTS:
            raise NotFound("Ticket not found")
        changes: dict[str, Any] = {
            "status": data.status,
            "resolution": data.resolution,
            "updated_at": utcnow(),
            "assigned_to": principal.uid,
        }
        if data.refund_amount_kobo:
            if not ticket.order_id:
                raise ValidationFailed("Refunds need an order")
            require(principal, Permission.REFUNDS_REQUEST)
            order = await self.orders.get(ticket.order_id)
            refundable = order.breakdown.total_kobo - order.refund_total_kobo
            if data.refund_amount_kobo > refundable:
                raise ValidationFailed(
                    "Refund amount exceeds the refundable balance", details={"refundable_kobo": refundable}
                )
            if not order.completed_at:
                # Refunding now stops the order (the kitchen and the rider are told to stop), and in full.
                require(principal, Permission.ORDERS_INTERVENE)
                if data.refund_amount_kobo != refundable:
                    raise ValidationFailed(
                        "An order that is not finished yet is refunded in full",
                        details={"refundable_kobo": refundable},
                    )
            target = OrderStatus.REFUND_PENDING
            await self.orders.transition(
                order.id,
                target,
                actor_type=ActorType.STAFF,
                actor_id=principal.uid,
                reason=f"Support ticket {ticket.id}: {data.resolution or ticket.category}",
                metadata={
                    **refund_meta(
                        data.refund_amount_kobo,
                        data.refund_liability,
                        "after_completion" if order.completed_at else "before_completion",
                        auto=False,
                    ),
                    "ticket_id": ticket.id,
                },
            )
        updated = ticket.model_copy(update=changes)
        await self.repos.tickets.save(updated)
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="ticket.updated",
            resource_type="support_ticket",
            resource_id=ticket.id,
            details={"status": data.status, "refund_amount_kobo": data.refund_amount_kobo},
        )
        await self._tell_opener(ticket, updated)
        return updated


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
    def __init__(self, repos: Repositories) -> None:
        self.repos = repos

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
            items = await self.repos.list_items(r.menu_id)
            groups = await self.repos.list_option_groups(r.menu_id)
            catalog.append((r, items, groups))
        deliver_by = data.deliver_by
        if deliver_by is not None and deliver_by.tzinfo is None:
            deliver_by = deliver_by.replace(tzinfo=UTC)
        req = PlannerRequest(
            budget_kobo=data.budget_kobo,
            party_size=data.party_size,
            location=data.location,
            now=utcnow(),
            deliver_by=deliver_by,
            dietary=dietary,
            exclude_allergens=allergens,
            cuisines={c.lower() for c in data.cuisines},
            include_drinks=data.include_drinks,
            max_options=data.max_options,
        )
        return plan_meals(req, catalog, await self.repos.get_pricing_config())
