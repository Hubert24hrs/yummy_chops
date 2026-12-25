"""Yummy Chops Rider endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from ...domain.geo import GeoPoint
from ...domain.order_state import OrderStatus
from ...errors import IncorrectCode
from ...security.rbac import require_rider
from ...services.business import BankInput
from ...services.rider_kyc import KycDetailsInput, KycUploadInput
from ..deps import Ctr, CurrentPrincipal, limit, run_idempotent
from ..serializers import rider_view

router = APIRouter(prefix="/v1/rider", tags=["rider"])
ACTIVE = [OrderStatus.RIDER_ASSIGNED, OrderStatus.PICKED_UP, OrderStatus.IN_TRANSIT]


class AvailabilityInput(BaseModel):
    online: bool


class LocationInput(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=5000)


class ReasonInput(BaseModel):
    reason: str | None = Field(default=None, max_length=300)


class DeliverInput(BaseModel):
    code: str = Field(pattern=r"^\d{4}$")
    # Required (true) when the order has cash to collect: pay on delivery and/or a package's COD amount.
    # The amount itself always comes from the server.
    cash_collected: bool = False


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
    """Offers waiting for this rider. `expires_in_seconds` is how long each has left by the server's clock: apps
    count down from it, so a phone (or server) whose clock is wrong still shows the right time to answer."""
    pending = await c.dispatch.pending_offers(principal)
    now = datetime.now(UTC)
    return [
        {
            **offer.model_dump(mode="json"),
            "expires_in_seconds": max(0, int((offer.expires_at - now).total_seconds())),
        }
        for offer in pending
    ]


@router.post("/offers/{assignment_id}/accept")
async def accept_offer(assignment_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    return rider_view(await c.dispatch.accept_offer(principal, assignment_id))


@router.post("/offers/{assignment_id}/decline", status_code=204)
async def decline_offer(assignment_id: str, data: ReasonInput, c: Ctr, principal: CurrentPrincipal) -> None:
    await c.dispatch.decline_offer(principal, assignment_id, data.reason)


ON_THE_JOB = ("rider_assigned", "picked_up", "in_transit")


@router.get("/deliveries")
async def deliveries(c: Ctr, principal: CurrentPrincipal, active: bool = True) -> list[dict[str, Any]]:
    require_rider(principal)
    orders = await c.orders.list_for_rider(principal.uid, ACTIVE if active else None)
    views = [rider_view(o) for o in orders]
    phones: dict[str, str | None] = {}
    for o, view in zip(orders, views, strict=True):  # the number to call at each place to collect from
        if o.restaurant_id not in phones:
            phones[o.restaurant_id] = await c.dispatch.shop_phone(o.restaurant_id)
        view["restaurant_phone"] = phones[o.restaurant_id] if o.status.value in ON_THE_JOB else None
    return views


@router.get("/trip")
async def trip(c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    """The rider's current work as planned trips: every place to collect from in the quickest order, then the
    customer, with phone numbers, what to collect and a Google Maps link for the whole route (ADR-0031)."""
    return {"trips": await c.dispatch.rider_trips(principal)}


@router.post("/deliveries/{order_id}/pickup")
async def pickup(order_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    require_rider(principal)
    return rider_view(await c.orders.rider_pickup(principal, order_id))


@router.post("/deliveries/{order_id}/in-transit")
async def in_transit(order_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    require_rider(principal)
    return rider_view(await c.orders.rider_in_transit(principal, order_id))


@router.post("/deliveries/{order_id}/deliver")
async def deliver(order_id: str, data: DeliverInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    require_rider(principal)
    key = f"code:{principal.uid}"
    c.rate_limiter.check(key, capacity=5, refill_per_second=0.02)
    try:
        order = await c.orders.rider_deliver(
            principal, order_id, data.code, cash_collected=data.cash_collected
        )
    except IncorrectCode:
        raise  # only wrong codes use up the rider's tries
    except Exception:
        c.rate_limiter.give_back(key, capacity=5)
        raise
    # A right code is not a guess: a trip of many orders is delivered with one code, one call per order.
    c.rate_limiter.give_back(key, capacity=5)
    return rider_view(order)


@router.post("/deliveries/{order_id}/unassign")
async def unassign(order_id: str, data: ReasonInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    require_rider(principal)
    order = await c.dispatch.unassign(principal, order_id, data.reason or "Rider unable to complete")
    return {"order_id": order.id, "status": order.status.value}


# ---- KYC (docs/adr/0027-rider-kyc.md): what a new rider completes before the team verifies them ----------------
@router.get("/kyc")
async def kyc(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.kyc.mine(principal)


@router.put("/kyc")
async def update_kyc(data: KycDetailsInput, c: Ctr, principal: CurrentPrincipal) -> Any:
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


@router.post("/payouts", status_code=201)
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
