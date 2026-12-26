"""Rider sign-up and the check of one valid ID card, done by hand by the team (docs/adr/0039-riders-one-id-card.md).

1. Sign-up (website `/ride` or the rider app): full name, WhatsApp number, email, residential address. The person gets
   the rider app at once (the `rider` role), with a pending rider profile. They cannot go online yet.
2. In the rider app: which ID it is (national ID or NIN slip, driver's licence, voter's card, passport) and one photo
   of it. Then Submit. Nothing else is asked for.
3. The team looks at it in the Command Centre (a clear photo, the same name, not expired) and either verifies the
   rider (the Verified badge; they may now go online) or says what must change; the rider sends a new photo.

Files stay private (see services/files.py).
"""

from __future__ import annotations

import base64
import binascii
import logging
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from ..domain.models import (
    EARLIER_DOCUMENTS,
    ID_CARD,
    ID_TYPES,
    IdType,
    KycDocument,
    RiderKyc,
    RiderProfile,
    RiderStatus,
    VehicleType,
)
from ..domain.notices import Notice
from ..errors import Conflict, InvalidTransition, NotFound, ValidationFailed
from ..ledger.audit import AuditLog
from ..repositories import Repositories, Transaction
from ..security.rbac import Permission, Principal, Role, require, require_rider
from .files import EXTENSIONS, FileStore, check_upload
from .infra import IdentityAdmin
from .notices import Notifier

logger = logging.getLogger(__name__)

IMAGES = {"image/jpeg", "image/png", "image/webp"}
EDITABLE = ("draft", "needs_changes")


def utcnow() -> datetime:
    return datetime.now(UTC)


OLD_APP = "Only a photo of your ID card is needed now. Please update the app."


class KycInput(BaseModel):
    id_type: IdType | None = None  # rider apps from before ADR-0039 send their longer form without it


class KycUploadInput(BaseModel):
    """A photo, base64-encoded (at most 5 MB once decoded)."""

    data: str = Field(min_length=4, max_length=7_200_000)


class KycDecisionInput(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=500)


class RiderKycService:
    def __init__(
        self,
        repos: Repositories,
        files: FileStore,
        identity: IdentityAdmin,
        audit: AuditLog,
        notifier: Notifier,
    ) -> None:
        self.repos = repos
        self.files = files
        self.identity = identity
        self.audit = audit
        self.notifier = notifier

    # ------------------------------------------------------------------------------------------------ sign-up
    async def start(
        self,
        uid: str,
        *,
        full_name: str,
        whatsapp_phone: str,
        email: str,
        residential_address: str,
        vehicle: VehicleType = VehicleType.MOTORCYCLE,
        plate_number: str | None = None,
    ) -> RiderKyc:
        """A new rider signed up: they get the rider app (role) and a pending profile, and can send their ID card. Somebody
        who was turned down may sign up again: the team decides once more."""
        kyc = await self.repos.rider_kyc.get(uid)
        again = kyc is not None and kyc.status == "rejected"
        if await self.repos.riders.get(uid) is None:
            await self.repos.riders.create(
                RiderProfile(
                    uid=uid,
                    name=full_name,
                    phone=whatsapp_phone,
                    vehicle=vehicle,
                    plate_number=plate_number,
                    status=RiderStatus.PENDING,
                    created_at=utcnow(),
                )
            )
        elif again:
            await self.repos.riders.update(
                uid, {"name": full_name, "phone": whatsapp_phone, "status": RiderStatus.PENDING.value}
            )
        if kyc is None:
            kyc = RiderKyc(
                uid=uid,
                full_name=full_name,
                whatsapp_phone=whatsapp_phone,
                email=email,
                residential_address=residential_address,
                updated_at=utcnow(),
            )
            await self.repos.rider_kyc.create(kyc)
        elif again:
            await self.repos.rider_kyc.update(
                uid,
                {
                    "status": "draft",
                    "full_name": full_name,
                    "whatsapp_phone": whatsapp_phone,
                    "email": email,
                    "residential_address": residential_address,
                    "submitted_at": None,
                    "reviewed_at": None,
                    "reviewed_by": None,
                    "review_note": None,
                    "updated_at": utcnow(),
                },
            )
            kyc = await self._get(uid)
        claims = await self.identity.get_claims(uid)
        roles = set(claims.get("roles", [])) | {Role.RIDER.value}
        await self.identity.set_claims(uid, sorted(roles), claims.get("restaurant_roles", {}))
        return kyc

    # ------------------------------------------------------------------------------------------------ the rider

    async def mine(self, principal: Principal) -> dict[str, Any]:
        """`suspended`: they can't work, whatever became of their ID card. (Somebody whose sign-up was turned down reads that.)"""
        require_rider(principal)
        kyc = await self._get(principal.uid, create=True)
        rider = await self.repos.riders.get(principal.uid)
        stopped = rider is not None and rider.status == RiderStatus.SUSPENDED and kyc.status != "rejected"
        return {**self.view(kyc), "suspended": stopped}

    async def update(self, principal: Principal, data: KycInput) -> dict[str, Any]:
        require_rider(principal)
        if data.id_type is None:
            raise ValidationFailed(OLD_APP)
        kyc = self._editable(await self._get(principal.uid, create=True))
        await self.repos.rider_kyc.update(kyc.uid, {"id_type": data.id_type, "updated_at": utcnow()})
        return await self.mine(principal)

    async def upload(self, principal: Principal, kind: str, data: str) -> dict[str, Any]:
        require_rider(principal)
        if kind != ID_CARD:
            raise NotFound(OLD_APP)
        kyc = self._editable(await self._get(principal.uid, create=True))
        if data.startswith("data:") and "," in data:
            data = data.split(",", 1)[1]  # a data URL from a browser
        try:
            raw = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValidationFailed("The file could not be read") from exc
        content_type = check_upload(raw, IMAGES)
        # A new photo replaces the old one, so storage cannot grow with every upload.
        path = f"applications/{kyc.uid}/kyc/{kind}.{EXTENSIONS[content_type]}"
        await self.files.put(path, raw, content_type)
        document = KycDocument(path=path, content_type=content_type, size=len(raw), uploaded_at=utcnow())

        async def add(tx: Transaction) -> str | None:
            # Read again: it may have been submitted while this file was stored.
            latest = self._editable(RiderKyc.model_validate(await tx.get(f"rider_kyc/{kyc.uid}")))
            documents = {**latest.documents, kind: document}
            tx.update(
                f"rider_kyc/{kyc.uid}",
                {
                    "documents": {key: doc.model_dump(mode="json") for key, doc in documents.items()},
                    "updated_at": utcnow(),
                },
            )
            return latest.documents[kind].path if kind in latest.documents else None

        replaced = await self.repos.store.run_transaction(add)
        if (
            replaced and replaced != path
        ):  # a PNG sent again as a JPEG: no copy of somebody's papers stays behind
            try:
                await self.files.delete(replaced)
            except Exception:
                logger.exception("could not delete a replaced KYC document")
        return await self.mine(principal)

    async def document(self, principal: Principal, uid: str, kind: str) -> tuple[bytes, str]:
        """A file, for the rider who uploaded it or the reviewing team. Who of the team looked at it is kept."""
        if principal.uid == uid:
            require_rider(principal)
        else:
            require(principal, Permission.APPLICATIONS_REVIEW)
        kyc = await self._get(uid)
        found = kyc.documents.get(kind)
        if found is None:
            raise NotFound("Not uploaded yet")
        if principal.uid != uid:
            await self.audit.record(
                actor_id=principal.uid,
                actor_roles=principal.audit_roles(),
                action="rider_kyc.document_opened",
                resource_type="rider_kyc",
                resource_id=uid,
                details={"document": kind},
            )
        return await self.files.get(found.path)

    async def submit(self, principal: Principal) -> dict[str, Any]:
        require_rider(principal)
        kyc = self._editable(await self._get(principal.uid, create=True))
        if missing := self.missing(kyc):
            raise ValidationFailed("Still to do: " + "; ".join(missing))
        now = utcnow()
        await self.repos.rider_kyc.update(
            kyc.uid, {"status": "submitted", "submitted_at": now, "updated_at": now}
        )
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action="rider_kyc.submitted",
            resource_type="rider_kyc",
            resource_id=kyc.uid,
            details={"id_type": kyc.id_type},
        )
        return await self.mine(principal)

    # ------------------------------------------------------------------------------------------------ the team
    async def list(self, principal: Principal, status: str | None = None) -> list[dict[str, Any]]:
        require(principal, Permission.APPLICATIONS_REVIEW)
        where: list[Any] = [("status", "==", status)] if status else []
        found = await self.repos.rider_kyc.find(where=where, limit=200)
        found.sort(
            key=lambda k: k.submitted_at or k.updated_at or datetime.min.replace(tzinfo=UTC), reverse=True
        )
        return [
            {
                "uid": k.uid,
                "full_name": k.full_name,
                "whatsapp_phone": k.whatsapp_phone,
                "status": k.status,
                "submitted_at": k.submitted_at.isoformat() if k.submitted_at else None,
                "id_label": ID_TYPES[k.id_type] if k.id_type else None,
                "missing": len(self.missing(k)),
            }
            for k in found
        ]

    async def detail(self, principal: Principal, uid: str) -> dict[str, Any]:
        """The rider's own view, plus what they sent with the longer form before ADR-0039."""
        require(principal, Permission.APPLICATIONS_REVIEW)
        kyc = await self._get(uid)
        return {
            **self.view(kyc),
            "id_label": ID_TYPES[kyc.id_type] if kyc.id_type else None,
            "earlier_documents": [
                {
                    "kind": kind,
                    "label": EARLIER_DOCUMENTS.get(kind, kind.replace("_", " ").capitalize()),
                    "content_type": doc.content_type,
                    "uploaded_at": doc.uploaded_at,
                }
                for kind, doc in sorted(kyc.documents.items())
                if kind != ID_CARD
            ],
        }

    async def decide(self, principal: Principal, uid: str, data: KycDecisionInput) -> dict[str, Any]:
        require(principal, Permission.APPLICATIONS_REVIEW)
        kyc = await self._get(uid)
        if kyc.status != "submitted":
            decided = kyc.status != "draft"
            raise InvalidTransition(
                "Somebody has decided about it already"
                if decided
                else "The rider has not sent anything to check yet"
            )
        note = (data.note or "").strip() or None
        if data.approve:
            await self.verify(uid, reviewer_uid=principal.uid, note=note)
        else:
            if note is None:
                raise ValidationFailed("Say what the rider must change")
            now = utcnow()
            await self.repos.rider_kyc.update(
                uid,
                {
                    "status": "needs_changes",
                    "reviewed_at": now,
                    "reviewed_by": principal.uid,
                    "review_note": note,
                    "updated_at": now,
                },
            )
            await self.notifier.notify_user(
                uid,
                "Please send your ID card again",
                note,
                kind=Notice.RIDER_KYC,
            )
        await self.audit.record(
            actor_id=principal.uid,
            actor_roles=principal.audit_roles(),
            action=f"rider_kyc.{'verified' if data.approve else 'changes_requested'}",
            resource_type="rider_kyc",
            resource_id=uid,
            details={"note": note},
        )
        return await self.detail(principal, uid)

    async def verify(self, uid: str, *, reviewer_uid: str, note: str | None) -> str:
        """The team checked the ID card: the rider is verified (the badge) and may go online. Also closes their sign-up
        application, so it no longer waits on the Applications page."""
        kyc = await self.repos.rider_kyc.get(uid)
        if (
            kyc is None or kyc.status != "submitted" or self.missing(kyc)
        ):  # or it is the longer form of before
            raise Conflict("The rider has not sent their ID card yet")
        profile = await self.repos.riders.get(uid)
        if profile is not None and profile.status == RiderStatus.SUSPENDED:
            raise Conflict("This rider is suspended. End the suspension on the Riders page first.")
        now = utcnow()
        await self.repos.rider_kyc.update(
            uid,
            {
                "status": "verified",
                "reviewed_at": now,
                "reviewed_by": reviewer_uid,
                "review_note": note,
                "updated_at": now,
            },
        )
        if profile is None:
            await self.repos.riders.create(
                RiderProfile(uid=uid, name=kyc.full_name, phone=kyc.whatsapp_phone, created_at=now)
            )
        await self.repos.riders.update(uid, {"status": RiderStatus.ACTIVE.value, "verified_at": now})
        for app in await self.repos.applications.find(
            where=[("applicant_uid", "==", uid), ("type", "==", "rider")], limit=10
        ):
            if app.status in ("submitted", "in_review"):
                await self.repos.applications.update(
                    app.id,
                    {
                        "status": "approved",
                        "decided_at": now,
                        "decided_by": reviewer_uid,
                        "decision_reason": note,
                        "created_entity_id": uid,
                    },
                )
        await self.notifier.notify_user(
            uid,
            "You're verified",
            "Your ID card was accepted: you can now go online and take deliveries",
            kind=Notice.RIDER_KYC,
        )
        return uid

    async def reject(self, uid: str, *, reviewer_uid: str, note: str | None) -> None:
        """The sign-up was turned down: the rider cannot go online. (One who works already, or is suspended, is only told
        so: whether they may work is decided on their own page.)"""
        rider = await self.repos.riders.get(uid)
        if rider is not None and rider.status != RiderStatus.PENDING:
            return
        now = utcnow()
        if await self.repos.rider_kyc.get(uid) is not None:
            await self.repos.rider_kyc.update(
                uid,
                {"status": "rejected", "reviewed_at": now, "reviewed_by": reviewer_uid, "review_note": note},
            )
        if rider is not None:
            await self.repos.riders.update(uid, {"status": RiderStatus.SUSPENDED.value, "is_online": False})

    # ------------------------------------------------------------------------------------------------ helpers
    async def _get(self, uid: str, *, create: bool = False) -> RiderKyc:
        kyc = await self.repos.rider_kyc.get(uid)
        if kyc is not None:
            return kyc
        if not create:
            raise NotFound("This rider has not signed up for the ID check")
        profile = await self.repos.riders.get(uid)
        kyc = RiderKyc(
            uid=uid,
            full_name=profile.name if profile else "",
            whatsapp_phone=(profile.phone or "") if profile else "",
            updated_at=utcnow(),
        )
        await self.repos.rider_kyc.create(kyc)
        return kyc

    @staticmethod
    def _editable(kyc: RiderKyc) -> RiderKyc:
        if kyc.status not in EDITABLE:
            raise InvalidTransition(
                {
                    "submitted": "Your ID card is with the team for review",
                    "verified": "You are verified already",
                }.get(kyc.status, "Your sign-up was turned down. Please contact support.")
            )
        return kyc

    @staticmethod
    def missing(kyc: RiderKyc) -> list[str]:
        """What is still needed before it can be submitted, in the order the app shows it."""
        return [
            *([] if kyc.id_type else ["the kind of ID"]),
            *([] if ID_CARD in kyc.documents else ["a photo of the ID"]),
        ]

    def view(self, kyc: RiderKyc) -> dict[str, Any]:
        card = kyc.documents.get(ID_CARD)
        return {
            **kyc.model_dump(mode="json", exclude={"documents"}),
            "id_types": [{"key": key, "label": label} for key, label in ID_TYPES.items()],
            "documents": {
                ID_CARD: {
                    "label": "Photo of the ID",
                    "uploaded": card is not None,
                    "content_type": card.content_type if card else None,
                    "uploaded_at": card.uploaded_at.isoformat() if card else None,
                }
            },
            "missing": self.missing(kyc),
            "editable": kyc.status in EDITABLE,
        }


__all__ = ["KycDecisionInput", "KycInput", "KycUploadInput", "RiderKycService"]
