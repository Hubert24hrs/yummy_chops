"""Yummy Chops Command Centre endpoints (staff only; every mutation is audited by the service layer)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ...domain.models import RestaurantStatus, RiderStatus, Voucher
from ...domain.operations import OperationsConfig
from ...domain.order_rules import staff_moves
from ...domain.order_state import OrderStatus
from ...domain.pricing import PricingConfig
from ...security.rbac import Permission, require
from ...services.admin import PromoCodeInput, RolesInput, SwitchInput
from ...services.engagement import TicketResolution
from ...services.orders import Confirmation
from ...services.rider_kyc import KycDecisionInput
from ...services.watch import AlertUpdate, IncidentInput
from ..deps import Ctr, CurrentPrincipal
from ..serializers import staff_view

router = APIRouter(prefix="/v1/admin", tags=["admin"])


class TransitionInput(BaseModel):
    to: OrderStatus
    reason: str = Field(min_length=3, max_length=500)
    refund_amount_kobo: int | None = Field(default=None, gt=0)
    liability: Literal["restaurant", "platform"] = "platform"
    confirmation: Confirmation | None = None  # how we know that the customer has it, for "delivered"


class AssignInput(BaseModel):
    rider_uid: str
    reason: str | None = Field(default=None, min_length=3, max_length=300)
    override: bool = False  # also a rider who does not fit: offline, far away, busy


class DecisionInput(BaseModel):
    approve: bool
    reason: str | None = Field(default=None, max_length=500)


class RefundDecisionInput(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=500)


class RefundOutcomeInput(BaseModel):
    made: bool
    note: str = Field(max_length=500)


class StatusInput(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class RestaurantStatusInput(StatusInput):
    status: RestaurantStatus


class CommissionInput(StatusInput):
    commission_bps: int | None = Field(ge=0, le=5_000)  # None: the commission of the price settings


class RiderStatusInput(StatusInput):
    status: RiderStatus


class SettlementPeriod(BaseModel):
    period_start: datetime
    period_end: datetime


class PaidInput(BaseModel):
    bank_reference: str = Field(min_length=4, max_length=120)


class PayoutDecisionInput(BaseModel):
    approve: bool
    bank_reference: str | None = Field(default=None, max_length=120)


@router.get("/overview")
async def overview(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.admin.overview(principal)


@router.get("/analytics")
async def analytics(
    c: Ctr, principal: CurrentPrincipal, days: Annotated[int, Query(ge=1, le=90)] = 14
) -> Any:
    return await c.admin.platform_analytics(principal, days)


@router.get("/orders")
async def orders(
    c: Ctr,
    principal: CurrentPrincipal,
    status: OrderStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[dict[str, Any]]:
    return [staff_view(o) for o in await c.orders.list_all(principal, status, limit)]


@router.get("/orders/{order_id}")
async def order_detail(order_id: str, c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    require(principal, Permission.ORDERS_READ_ALL)
    order = await c.orders.get(order_id)
    detail: dict[str, Any] = {
        "order": staff_view(order),
        "events": await c.orders.events(principal, order_id),
        "moves": [m.view() for m in staff_moves(order)] if principal.can(Permission.ORDERS_INTERVENE) else [],
        "offers": await c.dispatch.offers_for(order),
        "alerts": await c.watch.for_order(principal, order_id),
        "notices": await c.notifier.about_order(order.customer_id, order_id),
    }
    if principal.can(Permission.PAYMENTS_READ):
        detail["payments"] = await c.payments.payments_for_order(order_id)
    if principal.can(Permission.LEDGER_READ):
        detail["ledger"] = await c.admin.order_ledger(principal, order_id)
    return detail


@router.post("/orders/{order_id}/transition")
async def transition(order_id: str, data: TransitionInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    order = await c.orders.intervene(
        principal,
        order_id,
        data.to,
        data.reason,
        data.refund_amount_kobo,
        data.liability,
        data.confirmation,
    )
    return staff_view(order)


@router.post("/orders/{order_id}/assign-rider")
async def assign_rider(order_id: str, data: AssignInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """The team chooses the rider, also instead of one who has not collected the order yet. When the rider does not fit:
    409 `rider_not_suitable`, and `details.problems` says why; `override` gives it to them anyway."""
    return staff_view(
        await c.dispatch.manual_assign(
            principal, order_id, data.rider_uid, data.reason, override=data.override
        )
    )


@router.post("/orders/{order_id}/unassign-rider")
async def unassign_rider(order_id: str, data: StatusInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """Take the rider off an order they have not collected; another one is looked for at once."""
    require(principal, Permission.DISPATCH_MANUAL)
    return staff_view(await c.dispatch.unassign(principal, order_id, data.reason))


@router.get("/applications")
async def applications(
    c: Ctr,
    principal: CurrentPrincipal,
    status: str | None = None,
    type: Literal["restaurant", "rider"] | None = None,
) -> Any:
    return await c.applications.list(principal, status, type)


@router.post("/applications/{application_id}/decision")
async def decide_application(
    application_id: str, data: DecisionInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    return await c.applications.decide(principal, application_id, approve=data.approve, reason=data.reason)


@router.get("/restaurants")
async def restaurants(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.admin.list_restaurants(principal)


@router.put("/restaurants/{restaurant_id}/status", status_code=204)
async def restaurant_status(
    restaurant_id: str, data: RestaurantStatusInput, c: Ctr, principal: CurrentPrincipal
) -> None:
    await c.admin.set_restaurant_status(principal, restaurant_id, data.status, data.reason)


@router.put("/restaurants/{restaurant_id}/commission", status_code=204)
async def restaurant_commission(
    restaurant_id: str, data: CommissionInput, c: Ctr, principal: CurrentPrincipal
) -> None:
    await c.admin.set_commission(principal, restaurant_id, data.commission_bps, data.reason)


@router.get("/riders")
async def riders(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.admin.list_riders(principal)


@router.put("/riders/{uid}/status", status_code=204)
async def rider_status(uid: str, data: RiderStatusInput, c: Ctr, principal: CurrentPrincipal) -> None:
    await c.admin.set_rider_status(principal, uid, data.status, data.reason)


@router.put("/users/{uid}/roles")
async def set_roles(uid: str, data: RolesInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.admin.set_roles(principal, uid, data)


# ---- businesses and their branches (docs/adr/0028-business-branches-and-split-payments.md) -------------------
@router.get("/businesses")
async def businesses(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.businesses.list_all(principal)


# ---- riders' ID cards (docs/adr/0039-riders-one-id-card.md) --------------------------------------------------
@router.get("/rider-kyc")
async def rider_kyc_list(c: Ctr, principal: CurrentPrincipal, status: str | None = None) -> Any:
    return await c.kyc.list(principal, status)


@router.get("/rider-kyc/{uid}")
async def rider_kyc_detail(uid: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.kyc.detail(principal, uid)


@router.get("/rider-kyc/{uid}/documents/{kind}")
async def rider_kyc_document(uid: str, kind: str, c: Ctr, principal: CurrentPrincipal) -> Response:
    data, content_type = await c.kyc.document(principal, uid, kind)
    return Response(content=data, media_type=content_type, headers={"Cache-Control": "private, no-store"})


@router.post("/rider-kyc/{uid}/decision")
async def rider_kyc_decision(uid: str, data: KycDecisionInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.kyc.decide(principal, uid, data)


@router.get("/refunds")
async def refunds(c: Ctr, principal: CurrentPrincipal, status: str | None = None) -> Any:
    return await c.payments.list_refunds(principal, status)


@router.post("/refunds/{refund_id}/decision")
async def refund_decision(
    refund_id: str, data: RefundDecisionInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    return await c.payments.decide_refund(principal, refund_id, approve=data.approve, note=data.note)


@router.post("/refunds/{refund_id}/retry")
async def retry_refund(refund_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    """Send a refund that failed at the payment provider again (finance)."""
    return await c.payments.retry_refund(principal, refund_id)


@router.post("/refunds/{refund_id}/outcome")
async def refund_outcome(
    refund_id: str, data: RefundOutcomeInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    """How a refund the provider never settled turned out, looked up in the provider's dashboard (finance)."""
    return await c.payments.settle_unanswered_refund(principal, refund_id, made=data.made, note=data.note)


@router.get("/payments")
async def payments(c: Ctr, principal: CurrentPrincipal, status: str | None = None) -> Any:
    return await c.payments.list_payments(principal, status)


@router.get("/ledger")
async def ledger(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.admin.ledger_overview(principal)


@router.post("/settlements/generate", status_code=201)
async def generate_settlements(data: SettlementPeriod, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.admin.generate_settlements(principal, data.period_start, data.period_end)


@router.get("/settlements")
async def settlements(c: Ctr, principal: CurrentPrincipal, restaurant_id: str | None = None) -> Any:
    return await c.admin.list_settlements(principal, restaurant_id)


@router.post("/settlements/{settlement_id}/paid")
async def settlement_paid(settlement_id: str, data: PaidInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.admin.mark_settlement_paid(principal, settlement_id, data.bank_reference)


@router.get("/payouts")
async def payouts(c: Ctr, principal: CurrentPrincipal, status: str | None = None) -> Any:
    return await c.admin.list_rider_payouts(principal, status)


@router.post("/payouts/{payout_id}/decision")
async def payout_decision(
    payout_id: str, data: PayoutDecisionInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    return await c.admin.decide_rider_payout(
        principal, payout_id, approve=data.approve, bank_reference=data.bank_reference
    )


# ---------------------------------------------------------------- configuration


@router.get("/config/pricing")
async def get_pricing(c: Ctr, principal: CurrentPrincipal) -> PricingConfig:
    return await c.admin.get_pricing(principal)


@router.put("/config/pricing")
async def put_pricing(data: PricingConfig, c: Ctr, principal: CurrentPrincipal) -> PricingConfig:
    return await c.admin.update_pricing(principal, data)


@router.get("/config/operations")
async def get_operations(c: Ctr, principal: CurrentPrincipal) -> Any:
    """How long a shop has to answer, when a rider is called, what counts as late. `defaults`: the values that count
    where the document leaves them open."""
    return await c.limits.document(principal)


@router.put("/config/operations")
async def put_operations(data: OperationsConfig, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.limits.save(principal, data)


@router.get("/flags")
async def flags(c: Ctr, principal: CurrentPrincipal) -> Any:
    require(principal, Permission.CONFIG_READ)
    return await c.switches.all()


@router.put("/flags/{key}")
async def set_flag(key: str, data: SwitchInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.admin.set_switch(principal, key, data)


@router.get("/audit")
async def audit(
    c: Ctr,
    principal: CurrentPrincipal,
    resource_type: str | None = None,
    resource_id: str | None = None,
    actor_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> Any:
    require(principal, Permission.AUDIT_READ)
    return await c.audit.list(
        resource_type=resource_type, resource_id=resource_id, actor_id=actor_id, limit=limit
    )


@router.get("/support/tickets")
async def tickets(c: Ctr, principal: CurrentPrincipal, status: str | None = None) -> Any:
    return await c.support.list(principal, status)


@router.get("/alerts")
async def alerts(c: Ctr, principal: CurrentPrincipal) -> Any:
    """What needs somebody now: orders that are stuck or late, riders who need help, refunds that wait."""
    return await c.watch.alerts(principal)


@router.post("/alerts/{alert_id}")
async def update_alert(alert_id: str, data: AlertUpdate, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.watch.update(principal, alert_id, data)


@router.post("/incidents", status_code=201)
async def open_incident(data: IncidentInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """Something the watch cannot see by itself, for the whole team to know about."""
    return await c.watch.open_incident(principal, data)


@router.get("/emergencies")
async def emergencies(c: Ctr, principal: CurrentPrincipal) -> Any:
    """Riders' emergency alerts that are still open. Every Command Centre page asks for these."""
    return await c.support.emergencies(principal)


@router.patch("/support/tickets/{ticket_id}")
async def resolve_ticket(ticket_id: str, data: TicketResolution, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.support.resolve(principal, ticket_id, data)


@router.get("/vouchers")
async def promo_codes(c: Ctr, principal: CurrentPrincipal) -> list[Voucher]:
    return await c.admin.promo_codes(principal)


@router.get("/vouchers/shops")
async def promo_code_shops(c: Ctr, principal: CurrentPrincipal) -> list[dict[str, str]]:
    return await c.admin.promo_code_shops(principal)


@router.put("/vouchers/{code}")
async def save_promo_code(code: str, data: PromoCodeInput, c: Ctr, principal: CurrentPrincipal) -> Voucher:
    return await c.admin.save_promo_code(principal, code, data)
