"""Yummy Chops Rider endpoints."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse, Response
from pydantic import AwareDatetime, BaseModel, Field

from ...domain.geo import GeoPoint
from ...domain.models import Order
from ...domain.order_state import OrderStatus
from ...domain.rider_reasons import DeclineCode, HandBackCode, ReportKind, in_words
from ...errors import CodeNeeded, IncorrectCode
from ...security.rbac import require_rider
from ...services.business import BankInput
from ...services.menu_tools import PhotoInput
from ...services.rider_kyc import KycInput, KycUploadInput
from ..deps import Ctr, CurrentPrincipal, limit, run_idempotent
from ..serializers import offer_view, rider_view

router = APIRouter(prefix="/v1/rider", tags=["rider"])
ACTIVE = [OrderStatus.RIDER_ASSIGNED, OrderStatus.PICKED_UP, OrderStatus.IN_TRANSIT]


class AvailabilityInput(BaseModel):
    online: bool


class LocationInput(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=5000)


class DeclineInput(BaseModel):
    reason_code: DeclineCode | None = None
    reason: str | None = Field(default=None, max_length=300)


class HandBackInput(BaseModel):
    reason_code: HandBackCode | None = None
    reason: str | None = Field(default=None, max_length=300)


class ArrivedInput(BaseModel):
    where: Literal["shop", "door"]


#: When the rider tapped, by their phone's clock: a tap without a connection reaches us later.
Tapped = Annotated[AwareDatetime | None, Field(description="When the rider tapped, by the phone's clock")]


class PickupInput(BaseModel):
    code: str | None = Field(default=None, max_length=12)
    at: Tapped = None


class DeliverInput(BaseModel):
    code: str = Field(pattern=r"^\d{4}$")
    at: Tapped = None


class ReportInput(BaseModel):
    kind: ReportKind
    note: str | None = Field(default=None, max_length=500)


class PayoutInput(BaseModel):
    amount_kobo: int = Field(gt=0)


class EmergencyInput(BaseModel):
    description: str = Field(min_length=3, max_length=1000)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    # How old that position is, counted by the phone (its clock may be wrong, so it sends no time).
    location_age_seconds: int | None = Field(default=None, ge=0, le=7 * 24 * 3600)


class EmergencyLocationInput(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


@router.get("/profile")
async def profile(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.dispatch.rider_profile(principal)


@router.put("/availability", dependencies=[Depends(limit("rider_availability"))])
async def availability(data: AvailabilityInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.dispatch.set_availability(principal, data.online)


@router.post("/location", status_code=204, dependencies=[Depends(limit("rider_location"))])
async def location(data: LocationInput, c: Ctr, principal: CurrentPrincipal) -> None:
    await c.dispatch.update_location(principal, GeoPoint(lat=data.lat, lng=data.lng), data.accuracy_m)


@router.get("/offers")
async def offers(c: Ctr, principal: CurrentPrincipal) -> Any:
    """Offers waiting for this rider."""
    pending = await c.dispatch.pending_offers(principal)
    now = datetime.now(UTC)
    return [offer_view(offer, now) for offer in pending]


async def _views(c: Any, orders: Sequence[Order]) -> list[dict[str, Any]]:
    """The rider's jobs, with the number to call at each place to collect from while they are on the job."""
    rules = (await c.limits.get()).riders
    phones: dict[str, str | None] = {}
    views = []
    for order in orders:
        view = rider_view(order, pickup_code=rules.pickup_code, ready_first=rules.pickup_needs_ready)
        shop = order.restaurant_id
        busy = order.status.value in ON_THE_JOB
        if busy and shop not in phones:
            phones[shop] = await c.dispatch.shop_phone(shop)
        views.append({**view, "restaurant_phone": phones[shop] if busy else None})
    return views


async def _answer(c: Any, order: Order) -> dict[str, Any]:
    return (await _views(c, [order]))[0]


async def _with_code(c: Any, uid: str, step: Callable[[], Awaitable[Order]]) -> Order:
    """A step that checks a code. Only wrong codes use up the rider's tries: a right one is not a guess (a trip of many
    orders is delivered with one code, one call per order)."""
    key = f"code:{uid}"
    c.rate_limiter.check(key, capacity=5, refill_per_second=0.02)
    try:
        order = await step()
    except Exception as error:
        if isinstance(error, CodeNeeded) or not isinstance(error, IncorrectCode):
            c.rate_limiter.give_back(key, capacity=5)
        raise
    c.rate_limiter.give_back(key, capacity=5)
    return order


@router.post("/offers/{assignment_id}/accept")
async def accept_offer(assignment_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await _answer(c, await c.dispatch.accept_offer(principal, assignment_id))


@router.post("/offers/{assignment_id}/decline", status_code=204)
async def decline_offer(assignment_id: str, data: DeclineInput, c: Ctr, principal: CurrentPrincipal) -> None:
    said = in_words(data.reason_code, data.reason)
    await c.dispatch.decline_offer(principal, assignment_id, said, data.reason_code)


ON_THE_JOB = ("rider_assigned", "picked_up", "in_transit")


@router.get("/deliveries")
async def deliveries(c: Ctr, principal: CurrentPrincipal, active: bool = True) -> list[dict[str, Any]]:
    """What the rider has in hand now, or with `active=false` their last hundred that are over, the newest first, each with
    what it brought them."""
    require_rider(principal)
    if active:
        return await _views(c, await c.orders.list_for_rider(principal.uid, ACTIVE))
    done = [o for o in await c.orders.list_for_rider(principal.uid, limit=100) if o.status not in ACTIVE]
    earned = await c.payments.earned_by_rider(principal.uid, done)
    return [{**view, "earned_kobo": earned[view["id"]]} for view in await _views(c, done)]


@router.get("/trip")
async def trip(c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    """The rider's current work as planned trips: every place to collect from in the quickest order, then the
    customer, with phone numbers, what to collect and a Google Maps link for the whole route (ADR-0031)."""
    return {"trips": await c.dispatch.rider_trips(principal)}


@router.post("/deliveries/{order_id}/arrived")
async def arrived(order_id: str, data: ArrivedInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """At the shop (or the sender's), or outside the customer's door: they hear of it."""
    require_rider(principal)
    return await _answer(c, await c.orders.rider_arrived(principal, order_id, data.where))


@router.post("/deliveries/{order_id}/pickup")
async def pickup(order_id: str, c: Ctr, principal: CurrentPrincipal, data: PickupInput | None = None) -> Any:
    require_rider(principal)
    given = data or PickupInput()
    order = await _with_code(
        c,
        principal.uid,
        lambda: c.orders.rider_pickup(principal, order_id, code=given.code, tapped_at=given.at),
    )
    return await _answer(c, order)


@router.post("/deliveries/{order_id}/in-transit")
async def in_transit(order_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    require_rider(principal)
    return await _answer(c, await c.orders.rider_in_transit(principal, order_id))


@router.post("/deliveries/{order_id}/deliver")
async def deliver(order_id: str, data: DeliverInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    require_rider(principal)
    order = await _with_code(
        c,
        principal.uid,
        lambda: c.orders.rider_deliver(principal, order_id, data.code, tapped_at=data.at),
    )
    return await _answer(c, order)


@router.post("/deliveries/{order_id}/photo", status_code=201, dependencies=[Depends(limit("delivery_photo"))])
async def add_photo(order_id: str, data: PhotoInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """A photo of what was handed over, if the rider wants to take one: JPEG, PNG or WebP, at most 5 MB. The customer's
    code is needed all the same."""
    require_rider(principal)
    return await c.proofs.add(principal, order_id, data.data)


@router.post("/deliveries/{order_id}/report", dependencies=[Depends(limit("rider_report"))])
async def report_problem(order_id: str, data: ReportInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """Something is in the way of this delivery. The team sees it at once; `text` says what to do next."""
    require_rider(principal)
    return await c.watch.report(principal, order_id, data.kind, data.note)


@router.post("/deliveries/{order_id}/unassign", dependencies=[Depends(limit("hand_back"))])
async def unassign(order_id: str, data: HandBackInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """The rider can't bring it: before it is collected, with everything of the trip that is still at its shop."""
    require_rider(principal)
    said = in_words(data.reason_code, data.reason) or "Rider unable to complete"
    order = await c.dispatch.unassign(principal, order_id, said, data.reason_code)
    return {"order_id": order.id, "status": order.status.value}


# ---- one valid ID card (docs/adr/0039-riders-one-id-card.md), which the team checks before the rider may go online
@router.get("/kyc")
async def kyc(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.kyc.mine(principal)


@router.put("/kyc")
async def update_kyc(data: KycInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.kyc.update(principal, data)


@router.post("/kyc/documents/{kind}", dependencies=[Depends(limit("kyc_upload"))])
async def upload_kyc_document(kind: str, data: KycUploadInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.kyc.upload(principal, kind, data.data)


@router.get("/kyc/documents/{kind}")
async def kyc_document(kind: str, c: Ctr, principal: CurrentPrincipal) -> Response:
    data, content_type = await c.kyc.document(principal, principal.uid, kind)
    return Response(content=data, media_type=content_type, headers={"Cache-Control": "private, no-store"})


@router.post("/kyc/submit")
async def submit_kyc(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.kyc.submit(principal)


@router.get("/record")
async def record(c: Ctr, principal: CurrentPrincipal, days: Annotated[int, Query(ge=1, le=90)] = 30) -> Any:
    """How the signed-in rider did in the last days (ADR-0043)."""
    return await c.rider_records.mine(principal, days)


@router.get("/earnings")
async def earnings(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.admin.rider_earnings(principal)


@router.get("/banks")
async def banks(c: Ctr, principal: CurrentPrincipal) -> Any:
    require_rider(principal)
    return await c.businesses.banks()


@router.put("/bank", dependencies=[Depends(limit("bank_account"))])
async def set_bank(data: BankInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """The bank account withdrawals are paid into; answers with the name the bank has on it."""
    return await c.admin.set_rider_bank(principal, data)


@router.post("/payouts", status_code=201, dependencies=[Depends(limit("payout"))])
async def request_payout(
    data: PayoutInput,
    c: Ctr,
    principal: CurrentPrincipal,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> JSONResponse:
    async def run() -> Any:
        return await c.admin.request_rider_payout(principal, data.amount_kobo, str(idempotency_key))

    return await run_idempotent(
        c,
        scope=f"rider.payout:{principal.uid}",
        key=idempotency_key,
        payload=data.model_dump(),
        fn=run,
        success_status=201,
    )


@router.post("/emergency", status_code=201, dependencies=[Depends(limit("emergency"))])
async def emergency(data: EmergencyInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    require_rider(principal)
    location = GeoPoint(lat=data.lat, lng=data.lng) if data.lat is not None and data.lng is not None else None
    return await c.support.emergency(principal, data.description, location, data.location_age_seconds)


@router.put("/emergency/{ticket_id}/location", status_code=204, dependencies=[Depends(limit("emergency"))])
async def emergency_location(
    ticket_id: str, data: EmergencyLocationInput, c: Ctr, principal: CurrentPrincipal
) -> None:
    require_rider(principal)
    await c.support.emergency_location(principal, ticket_id, GeoPoint(lat=data.lat, lng=data.lng))
