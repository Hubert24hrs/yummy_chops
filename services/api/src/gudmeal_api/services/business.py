"""Businesses with branches, one menu and split card payments (docs/adr/0028-business-branches-and-split-payments.md).

A business has a unique ID (YCB-XXXXXX), an owner, one or more branches and one bank account:

* every branch is a merchant of its own (`Restaurant`: address, hours, orders, a manager's phone number) that sells
  the main branch's menu; customers see the branch nearest to them;
* a branch belongs to the city of the delivery zone it is in; once it exists, its address and pin change only through
  the kitchen location checks every shop has (services/locations.py: in the city's zones, pin near the address,
  bigger moves checked by Yummy Chops);
* items are tagged with the business ID;
* card payments are split by Paystack: the business's share goes straight to its bank account (a Paystack
  subaccount); the bank account number itself is never stored, only its last four digits. Only the owner sets or
  changes that account;
* suspension: while any branch is suspended the business cannot add a branch or open one that has not opened yet,
  and suspending the main branch also suspends the open branches that sell its menu (`suspend_branches_selling`).
"""

from __future__ import annotations

import json
import re
import secrets
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from ..domain.geo import GeoPoint, geohash_encode
from ..domain.models import Business, OptionalPlainText, PlainText, Restaurant, RestaurantStatus
from ..domain.notices import Notice
from ..domain.people import OptionalPhone
from ..errors import Conflict, NotFound, PaymentProviderError, PermissionDenied, ValidationFailed
from ..ledger.audit import AuditLog
from ..repositories import Repositories
from ..security.rbac import Permission, Principal, Role
from .catalog import slugify
from .infra import IdentityAdmin
from .notices import Notifier

ID_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"  # no 0/O or 1/I: read out over the phone without mistakes
#: Shops per business, the main one included. Every shop is one entry in the owner's sign-in roles, and Firebase
#: holds about 28 of them (MAX_CLAIMS_CHARS), so the limit people see stays below that.
MAX_BRANCHES = 25
#: Firebase refuses custom claims (the roles inside a sign-in token) longer than this many characters.
MAX_CLAIMS_CHARS = 1000
# Used when the API has no Paystack key (the local sandbox): bank accounts are not really checked.
SANDBOX_BANKS = [
    {"code": "044", "name": "Access Bank"},
    {"code": "058", "name": "Guaranty Trust Bank"},
    {"code": "011", "name": "First Bank of Nigeria"},
    {"code": "033", "name": "United Bank For Africa"},
    {"code": "057", "name": "Zenith Bank"},
    {"code": "999992", "name": "OPay"},
]
#: What people call a bank, by words of the name that Paystack has for it: the lists find it by both.
SHORT_NAMES: dict[str, list[str]] = {
    "guaranty trust": ["GTB", "GTBank", "GTCO"],
    "united bank for africa": ["UBA"],
    "first city monument": ["FCMB"],
    "first bank of nigeria": ["FBN", "FirstBank"],
    "union bank": ["UBN", "UnionBank"],
    "standard chartered": ["SCB"],
    "9payment service": ["9PSB"],
    "vfd microfinance": ["VBank", "V Bank"],
}


def utcnow() -> datetime:
    return datetime.now(UTC)


class BranchInput(BaseModel):
    # Names and addresses are shown on pages and maps: PlainText refuses the characters < and >.
    branch_name: OptionalPlainText = Field(default=None, max_length=60)
    address: PlainText = Field(min_length=5, max_length=200)
    area: PlainText = Field(default="", max_length=60)
    location: GeoPoint
    manager_phone: OptionalPhone = Field(default=None, max_length=20)


class BranchUpdate(BaseModel):
    """The branch's name and manager's number. Its address moves with the kitchen location checks
    (`PUT /v1/partner/restaurants/{id}/location`), like any shop's."""

    branch_name: OptionalPlainText = Field(default=None, max_length=60)
    manager_phone: OptionalPhone = Field(default=None, max_length=20)


class BankInput(BaseModel):
    bank_code: str = Field(min_length=3, max_length=10, pattern=r"^\d+$")
    account_number: str = Field(pattern=r"^\d{10}$", description="NUBAN: 10 digits")


class BusinessService:
    def __init__(
        self,
        repos: Repositories,
        identity: IdentityAdmin,
        audit: AuditLog,
        paystack: Any | None = None,  # PaystackProvider, when the API has a Paystack key
        notifier: Notifier | None = None,
    ) -> None:
        self.repos = repos
        self.identity = identity
        self.audit = audit
        self.paystack = paystack
        self.notifier = notifier
        self._banks: list[dict[str, Any]] | None = None

    # ------------------------------------------------------------------------------------------------ creating
    async def new_id(self) -> str:
        for _ in range(20):
            candidate = "YCB-" + "".join(secrets.choice(ID_ALPHABET) for _ in range(6))
            if await self.repos.businesses.get(candidate) is None:
                return candidate
        raise Conflict("Could not make a business ID: try again")

    async def create(
        self,
        *,
        owner_uid: str,
        main: Restaurant,
        email: str | None = None,
        branches: list[BranchInput] | None = None,
    ) -> Business:
        """A business for `main` (already saved): its ID goes on the main branch and every item, and each extra
        branch becomes a merchant selling the main branch's menu. The owner manages them all. What an earlier try had
        made before it stopped is not made again."""
        await self._check_room(owner_uid, [main.id, *_new_ids(len(branches or []))])
        before = await self.repos.businesses.find(where=[("main_restaurant_id", "==", main.id)], limit=1)
        business = (
            before[0]
            if before
            else Business(
                id=await self.new_id(),
                name=main.name,
                owner_uid=owner_uid,
                vertical=main.vertical,
                phone=main.phone,
                email=email,
                main_restaurant_id=main.id,
                created_at=utcnow(),
            )
        )
        if not before:
            await self.repos.businesses.create(business)
        await self.repos.restaurants.update(
            main.id,
            {"business_id": business.id, "branch_name": main.branch_name or main.area or "Main branch"},
        )
        for item in await self.repos.list_items(main.id):
            await self.repos.items.update(item.id, {"business_id": business.id})
        there = [
            r.id
            for r in await self.repos.restaurants.find(where=[("business_id", "==", business.id)], limit=100)
            if r.id != main.id
        ]
        # Branches from the sign-up form were checked by the team with the application.
        for branch in (branches or [])[len(there) :]:
            there.append((await self._new_branch(business, main, branch, strict=False)).id)
        await self._grant(owner_uid, [main.id, *there])
        return business

    async def _new_branch(
        self, business: Business, main: Restaurant, data: BranchInput, *, strict: bool = True
    ) -> Restaurant:
        zone = (await self.repos.get_pricing_config()).zone_for(data.location)
        if zone is None and strict:
            raise ValidationFailed(
                "That address is outside the areas we deliver. Pick it from the address search."
            )
        rid = uuid.uuid4().hex[:20]
        branch = main.model_copy(
            update={
                "id": rid,
                "city": zone.city if zone else main.city,
                "slug": f"{slugify(main.name)}-{rid[:4]}",
                "address": data.address.strip(),
                "area": data.area.strip(),
                "location": data.location,
                "geohash": geohash_encode(data.location.lat, data.location.lng, 9),
                "business_id": business.id,
                "menu_restaurant_id": main.menu_id,
                "branch_name": (data.branch_name or data.area or "Branch").strip(),
                "manager_phone": data.manager_phone,
                # Hidden until the owner opens it for orders (the menu is shared, the hours and staff are not).
                "status": RestaurantStatus.PENDING,
                "is_accepting_orders": False,
                "is_featured": False,
                "rating": 0.0,
                "rating_count": 0,
                "created_at": utcnow(),
            }
        )
        await self.repos.restaurants.create(branch)
        return branch

    async def _claims_with(self, uid: str, restaurant_ids: list[str]) -> tuple[list[str], dict[str, str]]:
        """The owner's sign-in roles once they also own `restaurant_ids`."""
        claims = await self.identity.get_claims(uid)
        roles = set(claims.get("roles", [])) | {Role.RESTAURANT_OWNER.value}
        restaurant_roles = {**claims.get("restaurant_roles", {}), **dict.fromkeys(restaurant_ids, "owner")}
        return sorted(roles), restaurant_roles

    async def _grant(self, uid: str, restaurant_ids: list[str]) -> None:
        roles, restaurant_roles = await self._claims_with(uid, restaurant_ids)
        await self.identity.set_claims(uid, roles, restaurant_roles)

    async def _check_room(self, uid: str, restaurant_ids: list[str]) -> None:
        """Before anything is written: the roles for these shops must still fit in the owner's sign-in token.
        Without this check Firebase refuses the roles after the branch exists, leaving a branch nobody can open."""
        roles, restaurant_roles = await self._claims_with(uid, restaurant_ids)
        if len(json.dumps({"roles": roles, "restaurant_roles": restaurant_roles})) > MAX_CLAIMS_CHARS:
            raise ValidationFailed(
                "One sign-in cannot manage this many shops. Please contact partner support to add more."
            )

    # ------------------------------------------------------------------------------------------------ the owner
    async def mine(self, principal: Principal) -> dict[str, Any]:
        """The owner's businesses, and their restaurants that are not in a business yet (to get an ID)."""
        businesses = [
            b
            for b in await self.repos.businesses.find(where=[("owner_uid", "==", principal.uid)], limit=20)
            if await self._still_owns(principal, b.main_restaurant_id)
        ]
        owned = [rid for rid, role in principal.restaurant_roles.items() if role == "owner"]
        loose = [
            {"restaurant_id": r.id, "name": r.name, "address": r.address, "area": r.area}
            for r in (await self.repos.restaurants.get_many(owned)).values()
            if not r.business_id
        ]
        return {"businesses": [await self.view(b) for b in businesses], "without_business": loose}

    async def claim(self, principal: Principal, restaurant_id: str) -> dict[str, Any]:
        """An owner's existing restaurant gets a business ID (and can then add branches and a bank account)."""
        restaurant = await self._owned_restaurant(principal, restaurant_id)
        if restaurant.business_id:
            raise Conflict("This shop already belongs to a business")
        business = await self.create(owner_uid=principal.uid, main=restaurant)
        await self._audit(principal, "business.created", business.id, {"restaurant_id": restaurant_id})
        return await self.view(business)

    async def add_branch(self, principal: Principal, business_id: str, data: BranchInput) -> dict[str, Any]:
        business = await self._owned(principal, business_id)
        branches = await self.repos.restaurants.find(where=[("business_id", "==", business.id)], limit=100)
        if any(b.status == RestaurantStatus.SUSPENDED for b in branches):
            # A suspended business cannot carry on from a new branch.
            raise PermissionDenied(
                "A branch of this business is suspended, so it cannot add branches. Please contact partner support."
            )
        if len(branches) >= MAX_BRANCHES:
            raise ValidationFailed(f"A business can have at most {MAX_BRANCHES} branches")
        main = await self.repos.restaurants.get(business.main_restaurant_id)
        if main is None:
            raise NotFound("The main branch is missing")
        await self._check_room(business.owner_uid, _new_ids(1))
        branch = await self._new_branch(business, main, data)
        await self._grant(business.owner_uid, [branch.id])
        await self._audit(principal, "business.branch_added", business.id, {"restaurant_id": branch.id})
        return await self.view(business)

    async def update_branch(
        self, principal: Principal, business_id: str, restaurant_id: str, data: BranchUpdate
    ) -> dict[str, Any]:
        business = await self._owned(principal, business_id)
        branch = await self.repos.restaurants.get(restaurant_id)
        if branch is None or branch.business_id != business.id:
            raise NotFound("Branch not found")
        patch: dict[str, Any] = {
            k: v.strip() if isinstance(v, str) else v for k, v in data.model_dump(exclude_unset=True).items()
        }
        if patch:
            await self.repos.restaurants.update(restaurant_id, patch)
        await self._audit(principal, "business.branch_updated", business.id, {"restaurant_id": restaurant_id})
        return await self.view(business)

    # ------------------------------------------------------------------------------------------------ the bank
    async def banks(self) -> list[dict[str, Any]]:
        if self._banks is None:
            banks = await self.paystack.list_banks() if self.paystack else SANDBOX_BANKS
            self._banks = [
                {
                    **bank,
                    "also": [
                        s
                        for words, also in SHORT_NAMES.items()
                        if words in bank["name"].lower()
                        for s in also
                    ],
                }
                for bank in sorted(banks, key=lambda b: b["name"].lower())
            ]
        return self._banks

    async def check_account(self, data: BankInput, *, sandbox_name: str) -> tuple[str, str]:
        """The bank's name and the name on the account, as the bank has it."""
        bank = next((b for b in await self.banks() if b["code"] == data.bank_code), None)
        if bank is None:
            raise ValidationFailed("Choose your bank from the list")
        if self.paystack is None:  # local sandbox: nothing real to check
            return bank["name"], f"{sandbox_name} (test account)"
        try:
            name = await self.paystack.resolve_account(
                account_number=data.account_number, bank_code=data.bank_code
            )
        except PaymentProviderError as exc:
            raise ValidationFailed(f"The bank did not recognise that account: {exc.message}") from exc
        if not name:
            raise ValidationFailed("The bank did not recognise that account. Check the number and the bank.")
        return bank["name"], name

    async def connect_bank(self, principal: Principal, business_id: str, data: BankInput) -> dict[str, Any]:
        """The business's bank account for split payments: checked with the bank, then given to Paystack as a
        subaccount. Only the last four digits are kept here. Only the owner may set or change it: staff who
        manage shops must not be able to point a business's money at another account."""
        business = await self._owned(principal, business_id)
        if business.owner_uid != principal.uid or not await self._still_owns(
            principal, business.main_restaurant_id
        ):
            raise PermissionDenied("Only the business's owner can set or change its bank account")
        bank_name, account_name = await self.check_account(data, sandbox_name=business.name)
        if self.paystack is None:  # local sandbox: nothing real to connect
            code = business.paystack_subaccount_code or f"ACCT_SANDBOX_{business.id}"
        else:
            try:
                code = await self.paystack.save_subaccount(
                    code=business.paystack_subaccount_code,
                    business_name=business.name,
                    bank_code=data.bank_code,
                    account_number=data.account_number,
                    email=business.email,
                    phone=business.phone,
                )
            except PaymentProviderError as exc:
                raise ValidationFailed(f"The bank account could not be connected: {exc.message}") from exc
        await self.repos.businesses.update(
            business.id,
            {
                "paystack_subaccount_code": code,
                "settlement_bank_code": data.bank_code,
                "settlement_bank_name": bank_name,
                "settlement_account_name": account_name,
                "settlement_account_last4": data.account_number[-4:],
                "settlement_changed_at": datetime.now(UTC),
            },
        )
        last4 = data.account_number[-4:]
        await self._audit(
            principal,
            "business.bank_connected",
            business.id,
            {"bank": bank_name, "account_name": account_name, "account_last4": last4},
        )
        if self.notifier is not None:  # so a change the owner did not make is noticed at once
            changed = business.paystack_subaccount_code is not None
            await self.notifier.notify_user(
                business.owner_uid,
                "Bank account changed" if changed else "Bank account connected",
                f"{business.name} is now paid into {bank_name}, account ending {last4} ({account_name}). "
                "If you did not do this, contact support straight away.",
                {"business_id": business.id, "restaurant_id": business.main_restaurant_id},
                kind=Notice.BUSINESS,
            )
        return await self.view(await self._owned(principal, business_id))

    # ------------------------------------------------------------------------------------------------ the team
    async def list_all(self, principal: Principal) -> list[dict[str, Any]]:
        if not principal.can(Permission.RESTAURANTS_MANAGE):
            raise PermissionDenied("Staff only")
        return [await self.view(b) for b in await self.repos.businesses.find(limit=500)]

    # ------------------------------------------------------------------------------------------------ helpers
    async def view(self, business: Business) -> dict[str, Any]:
        branches = await self.repos.restaurants.find(where=[("business_id", "==", business.id)], limit=100)
        branches.sort(key=lambda r: (r.id != business.main_restaurant_id, r.branch_name or r.area))
        data = business.model_dump(mode="json")
        data.pop("paystack_subaccount_code", None)
        data["bank_connected"] = bool(business.paystack_subaccount_code)
        data["branches"] = [
            {
                "restaurant_id": r.id,
                "branch_name": r.branch_name,
                "address": r.address,
                "area": r.area,
                "location": r.location.model_dump(),
                "manager_phone": r.manager_phone,
                "main": r.id == business.main_restaurant_id,
                "status": r.status.value,
                "is_accepting_orders": r.is_accepting_orders,
            }
            for r in branches
        ]
        return data

    async def _owned(self, principal: Principal, business_id: str) -> Business:
        business = await self.repos.businesses.get(business_id)
        if business is None:
            raise NotFound("Business not found")
        if principal.can(Permission.RESTAURANTS_MANAGE):
            return business
        if business.owner_uid != principal.uid or not await self._still_owns(
            principal, business.main_restaurant_id
        ):
            raise PermissionDenied("Only the business's owner can change it")
        return business

    async def _still_owns(self, principal: Principal, restaurant_id: str) -> bool:
        """The records name an owner; the sign-in roles say whether they still are one. The team may have taken
        the role away since, or given it after this person's current token was made."""
        if principal.restaurant_roles.get(restaurant_id) == "owner":
            return True
        claims = await self.identity.get_claims(principal.uid)
        return (claims.get("restaurant_roles") or {}).get(restaurant_id) == "owner"

    async def follow_roles(self, uid: str, restaurant_roles: dict[str, str]) -> None:
        """After the team changed someone's roles: the owner on record, who gets a shop's order alerts and
        manages its business, follows them. A shop that still has its owner keeps them. One whose owner goes gets the next
        one, also when they were an owner there already: or the money would go on to the bank account of who left."""
        owned = {rid for rid, role in restaurant_roles.items() if role == "owner"}
        for shop in await self.repos.restaurants.find(where=[("owner_uid", "==", uid)], limit=500):
            if shop.id not in owned:
                await self.repos.restaurants.update(shop.id, {"owner_uid": None})
                for other in await self.notifier.known_at(shop.id) if self.notifier else []:
                    theirs = (await self.identity.get_claims(other)).get("restaurant_roles") or {}
                    if other != uid and theirs.get(shop.id) == "owner":
                        await self.follow_roles(other, theirs)
                        break
        for shop in (await self.repos.restaurants.get_many(sorted(owned))).values():
            if shop.owner_uid is None:
                await self.repos.restaurants.update(shop.id, {"owner_uid": uid})
            business = await self.repos.businesses.get(shop.business_id) if shop.business_id else None
            if business is None or business.main_restaurant_id != shop.id or business.owner_uid == uid:
                continue
            claims = await self.identity.get_claims(business.owner_uid)
            if (claims.get("restaurant_roles") or {}).get(shop.id) != "owner":
                await self.repos.businesses.update(business.id, {"owner_uid": uid})

    async def _owned_restaurant(self, principal: Principal, restaurant_id: str) -> Restaurant:
        restaurant = await self.repos.restaurants.get(restaurant_id)
        if restaurant is None:
            raise NotFound("Shop not found")
        if not await self._still_owns(principal, restaurant_id):
            raise PermissionDenied("Only the shop's owner can do this")
        return restaurant

    async def _audit(
        self, principal: Principal, action: str, business_id: str, details: dict[str, Any]
    ) -> None:
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action=action,
            resource_type="business",
            resource_id=business_id,
            details=details,
        )


def valid_business_id(value: str) -> bool:
    return bool(re.fullmatch(r"YCB-[" + ID_ALPHABET + r"]{6}", value))


def _new_ids(count: int) -> list[str]:
    """Stand-ins, as long as real shop ids, for branches that do not exist yet (to measure the owner's roles)."""
    return [f"new-branch-{n:09d}" for n in range(count)]


async def suspend_branches_selling(repos: Repositories, restaurant_id: str) -> list[str]:
    """A suspended shop's menu is not sold anywhere: the open branches that sell it (a business's other branches,
    when the shop is its main branch) are suspended with it. Returns the branches stopped. Each stays suspended
    until staff activate it again; branches that had not opened yet are untouched (they cannot open while a
    branch of the business is suspended)."""
    stopped: list[str] = []
    branches = await repos.restaurants.find(where=[("menu_restaurant_id", "==", restaurant_id)], limit=100)
    for branch in branches:
        if branch.status == RestaurantStatus.ACTIVE:
            await repos.restaurants.update(branch.id, {"status": RestaurantStatus.SUSPENDED.value})
            stopped.append(branch.id)
    return stopped


__all__ = [
    "BankInput",
    "BranchInput",
    "BranchUpdate",
    "BusinessService",
    "suspend_branches_selling",
    "valid_business_id",
]
