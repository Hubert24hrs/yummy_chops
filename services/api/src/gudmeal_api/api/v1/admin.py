"""Yummy Chops Command Centre endpoints (staff only; every mutation is audited by the service layer)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from ...domain.models import RestaurantStatus, RiderStatus, Voucher
from ...domain.operations import OperationsConfig
from ...domain.order_rules import may_choose_rider, may_take_rider_off, staff_moves
from ...domain.order_state import OrderStatus
from ...domain.pricing import PricingConfig
from ...domain.refunds import Liability, ReasonCode, RefundLine
from ...security.rbac import Permission, require
from ...services.admin import PromoCodeInput, RolesInput, SwitchInput
from ...services.orders import Confirmation
from ...services.people import BlockInput, EmailInput, SearchInput, ShopRoleInput, StaffRolesInput
from ...services.refunds import RefundAccount
from ...services.rider_kyc import KycDecisionInput
from ...services.shop_records import LeaveOut
from ...services.support import TicketUpdate
from ...services.watch import AlertUpdate, IncidentInput
from ..deps import Ctr, CurrentPrincipal, limit
from ..serializers import staff_view, team_event_view

router = APIRouter(prefix="/v1/admin", tags=["admin"])


class TransitionInput(BaseModel):
    to: OrderStatus
    reason: str = Field(min_length=3, max_length=500)
    refund_amount_kobo: int | None = Field(
        default=None, gt=0
    )  # without one: what the rules give for the reason
    liability: Liability | None = None  # without one: whom the rule for the reason names
    reason_code: ReasonCode | None = None
    lines: list[RefundLine] = Field(default_factory=list, max_length=50)  # what the refund is about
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
    # It was made on the provider's own pages already: its number there. Then nothing is sent.
    provider_refund_id: str | None = Field(default=None, max_length=120)


class RefundOutcomeInput(BaseModel):
    made: bool
    note: str = Field(max_length=500)
    # Its number at the provider, when we never got one.
    provider_refund_id: str | None = Field(default=None, max_length=120)


class FlaggedPaymentInput(BaseModel):
    action: Literal["accept", "refund"]
    note: str = Field(max_length=500)


class GiveBackInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(min_length=5, max_length=500)
    amount_kobo: int | None = Field(default=None, gt=0)  # none: all that is left of the payment


class CheckInput(BaseModel):
    day: date


class StatusInput(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class RestaurantStatusInput(StatusInput):
    status: RestaurantStatus


class CommissionInput(StatusInput):
    commission_bps: int | None = Field(ge=0, le=5_000)  # None: the commission of the price settings


class RiderStatusInput(StatusInput):
    status: RiderStatus


class SettlementPeriod(BaseModel):
    period_start: datetime | None = None  # left out: where the last statement of each shop ended
    period_end: datetime


class PaidInput(BaseModel):
    bank_reference: str = Field(min_length=4, max_length=120)
    amount_kobo: int | None = Field(
        default=None, gt=0
    )  # what was transferred, when it is not all of the statement


class CameBackInput(BaseModel):
    note: str = Field(min_length=3, max_length=300)
    #: Of the transfer that came back: somebody else may have sent another one meanwhile.
    bank_reference: str | None = Field(default=None, max_length=120)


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
    code: Annotated[str | None, Query(max_length=64)] = None,
    before: AwareDatetime | None = None,
) -> list[dict[str, Any]]:
    """The newest first; `before` (`created_at` of the last one) for older ones. `code`: only what has this order code,
    tracking number or id, whatever its status."""
    found = await c.orders.list_all(principal, status, limit, code=code, before=before)
    return [staff_view(o) for o in found]


@router.get("/orders/{order_id}")
async def order_detail(order_id: str, c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    require(principal, Permission.ORDERS_READ_ALL)
    order = await c.orders.get(order_id)
    events = await c.orders.events(principal, order_id)
    names = await c.people.who_did(order, events)
    detail: dict[str, Any] = {
        "order": staff_view(order),
        "events": [team_event_view(e, order, names) for e in events],
        "moves": [m.view() for m in staff_moves(order)] if principal.can(Permission.ORDERS_INTERVENE) else [],
        "rider_actions": {"choose": may_choose_rider(order), "take_off": may_take_rider_off(order)}
        if principal.can(Permission.DISPATCH_MANUAL)
        else {"choose": False, "take_off": False},
        "offers": await c.dispatch.offers_for(order),
        "alerts": await c.watch.for_order(principal, order_id),
        "notices": await c.notifier.about_order(order.customer_id, order_id),
    }
    if principal.can(Permission.PAYMENTS_READ):
        detail["payments"] = await c.payments.payments_for_order(order_id)
    if principal.can(Permission.REFUNDS_REQUEST):
        detail["refunds"] = await c.payments.refunds_of(order)
    if principal.can(Permission.SUPPORT_MANAGE):
        detail["requests"] = await c.support.about_order(order_id)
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
        reason_code=data.reason_code,
        lines=data.lines,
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


@router.get("/restaurants/{restaurant_id}/record")
async def restaurant_record(
    restaurant_id: str,
    c: Ctr,
    principal: CurrentPrincipal,
    days: Annotated[int | None, Query(ge=1, le=90)] = None,
) -> Any:
    """How reliable a shop is, how the score is made, and every order that counts against it (ADR-0043)."""
    return await c.records.record(principal, restaurant_id, days)


@router.get("/orders/{order_id}/photo")
async def delivery_photo(order_id: str, c: Ctr, principal: CurrentPrincipal) -> Response:
    """What the rider photographed at the door, if they did."""
    require(principal, Permission.ORDERS_READ_ALL)
    data, content_type = await c.proofs.read(principal, order_id)
    return Response(content=data, media_type=content_type, headers={"Cache-Control": "private, no-store"})


@router.put("/orders/{order_id}/score-exclusion")
async def leave_out_of_score(order_id: str, data: LeaveOut, c: Ctr, principal: CurrentPrincipal) -> Any:
    """An order that was not the shop's fault no longer counts for its figures, or counts again."""
    return await c.records.leave_out(principal, order_id, data)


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


@router.get("/riders/{uid}/record")
async def rider_record(
    uid: str, c: Ctr, principal: CurrentPrincipal, days: Annotated[int, Query(ge=1, le=90)] = 30
) -> Any:
    """How a rider did in the last days, and the jobs behind the figures (ADR-0043)."""
    return await c.rider_records.record(principal, uid, days)


@router.put("/riders/{uid}/status", status_code=204)
async def rider_status(uid: str, data: RiderStatusInput, c: Ctr, principal: CurrentPrincipal) -> None:
    await c.admin.set_rider_status(principal, uid, data.status, data.reason)


# ---- customers and our own team (services/people.py). What is searched for comes as a body: addresses are logged.
@router.post("/customers/search", dependencies=[Depends(limit("people_search"))])
async def search_customers(data: SearchInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """By phone number, email address, the code of an order or the beginning of a name."""
    return await c.people.search(principal, data)


@router.get("/customers/{uid}")
async def customer(uid: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    """Their last orders, tickets, refunds and notices."""
    return await c.people.customer(principal, uid)


@router.put("/customers/{uid}/blocked")
async def block_customer(uid: str, data: BlockInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """A blocked customer places no new orders; what they ordered already goes on."""
    return await c.people.set_blocked(principal, uid, data)


@router.get("/team")
async def team(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.people.team(principal)


@router.post("/team/find", dependencies=[Depends(limit("people_search"))])
async def find_person(data: EmailInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """Somebody who is to join the team, by the email address of their account."""
    return await c.people.find(principal, data)


@router.put("/team/{uid}")
async def set_staff_roles(uid: str, data: StaffRolesInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """Somebody's roles on our team; what they are as a rider or at a shop stays. A role taken away signs them out."""
    return await c.people.set_staff_roles(principal, uid, data)


@router.get("/restaurants/{restaurant_id}/people")
async def shop_people(restaurant_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    """Who works at a shop: each opens it on the shops' website with an account of their own."""
    return await c.people.at_shop(principal, restaurant_id)


@router.put("/restaurants/{restaurant_id}/people/{uid}")
async def set_role_at_shop(
    restaurant_id: str, uid: str, data: ShopRoleInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    """What somebody is at one shop; null takes them off, which signs them out."""
    return await c.people.set_role_at_shop(principal, restaurant_id, uid, data)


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
    return await c.payments.decide_refund(
        principal,
        refund_id,
        approve=data.approve,
        note=data.note,
        provider_refund_id=data.provider_refund_id,
    )


@router.post("/refunds/{refund_id}/retry")
async def retry_refund(refund_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    """Send a refund that failed at the payment provider again (finance)."""
    return await c.payments.retry_refund(principal, refund_id)


@router.post("/refunds/{refund_id}/outcome")
async def refund_outcome(
    refund_id: str, data: RefundOutcomeInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    """How a refund the provider never settled turned out, looked up in the provider's dashboard (finance). The provider is
    asked as well, and what it says counts: 409 `still_running` while it has not finished."""
    return await c.payments.settle_unanswered_refund(
        principal, refund_id, made=data.made, note=data.note, provider_refund_id=data.provider_refund_id
    )


@router.post("/refunds/{refund_id}/bank-details")
async def refund_bank_details(
    refund_id: str, data: RefundAccount, c: Ctr, principal: CurrentPrincipal
) -> Any:
    """The customer told us their account for a refund in `needs_attention` (finance). Without `confirm` only the name on
    the account comes back; with it the refund is sent there."""
    return await c.refunds.account_by_team(principal, refund_id, data)


@router.get("/orders/{order_id}/refund-proposal")
async def refund_proposal(
    order_id: str,
    c: Ctr,
    principal: CurrentPrincipal,
    reason_code: ReasonCode | None = None,
    lines: Annotated[str, Query(max_length=400, pattern=r"^(\d+:\d+(,\d+:\d+)*)?$")] = "",
) -> Any:
    """What the refund rules give back for a reason, what is left of the order, and the reasons to choose from. `lines`:
    the things it is about as place:quantity, for example `0:1,2:3`."""
    chosen = [tuple(map(int, each.split(":"))) for each in lines.split(",") if each]
    return await c.refunds.proposal(
        principal, order_id, reason_code, [RefundLine(line=at, quantity=n) for at, n in chosen]
    )


@router.get("/payments")
async def payments(c: Ctr, principal: CurrentPrincipal, status: str | None = None) -> Any:
    return await c.payments.list_payments(principal, status)


@router.post("/payments/{payment_id}/resolve")
async def resolve_payment(
    payment_id: str, data: FlaggedPaymentInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    """A payment that is not what we asked for (`flagged`; finance): `accept` it when exactly the right amount came after
    all, or `refund` everything that arrived."""
    return await c.payments.resolve_flagged(principal, payment_id, action=data.action, note=data.note)


@router.post("/payments/{payment_id}/refund")
async def give_payment_back(payment_id: str, data: GiveBackInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """Ask for the money of a Yummy Chops Plus period to go back, all or a part. It waits on the Refunds page for somebody
    who looks after the money. (What was paid for an order is refunded on the order.)"""
    return await c.payments.ask_to_give_back(
        principal, payment_id, reason=data.reason, amount_kobo=data.amount_kobo
    )


@router.get("/checks")
async def money_checks(c: Ctr, principal: CurrentPrincipal) -> Any:
    """The daily comparisons of our books with the payment provider, the latest first."""
    return await c.money_checks.recent(principal)


@router.post("/checks")
async def check_again(data: CheckInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """Compare one day again (finance)."""
    return await c.money_checks.again(principal, data.day)


@router.get("/reports/money")
async def money_report(
    c: Ctr,
    principal: CurrentPrincipal,
    first: Annotated[date, Query(alias="from")],
    last: Annotated[date, Query(alias="to")],
) -> Any:
    """What came in, what went out and what is left, for whole days in Nigerian time."""
    return await c.reports.money(principal, first, last)


@router.get("/reports/transactions.csv", response_class=Response)
async def transactions_csv(
    c: Ctr,
    principal: CurrentPrincipal,
    first: Annotated[date, Query(alias="from")],
    last: Annotated[date, Query(alias="to")],
) -> Response:
    """Every line of the books of a period, for the accountant."""
    return Response(
        await c.reports.transactions_csv(principal, first, last),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="yummy-chops-{first}-{last}.csv"'},
    )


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
    return await c.admin.mark_settlement_paid(principal, settlement_id, data.bank_reference, data.amount_kobo)


@router.post("/settlements/{settlement_id}/returned")
async def settlement_returned(
    settlement_id: str, data: CameBackInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    """The bank sent the money back: the shop is owed it again."""
    return await c.admin.settlement_returned(principal, settlement_id, data.note, data.bank_reference)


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


@router.post("/payouts/{payout_id}/returned")
async def payout_returned(payout_id: str, data: CameBackInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """The bank sent the money back: it is in the rider's balance again."""
    return await c.admin.rider_payout_returned(principal, payout_id, data.note)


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
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> Any:
    """Who did what, the newest first. `since` and `until` (not included): records of a time long ago."""
    require(principal, Permission.AUDIT_READ)
    return await c.audit.list(
        resource_type=resource_type,
        resource_id=resource_id,
        actor_id=actor_id,
        since=since,
        until=until,
        limit=limit,
    )


@router.get("/support/tickets")
async def tickets(
    c: Ctr,
    principal: CurrentPrincipal,
    status: str | None = None,
    category: str | None = None,
    restaurant_id: str | None = None,
    rider_id: str | None = None,
    assigned_to: str | None = None,
    overdue: bool = False,
    q: Annotated[str | None, Query(max_length=120)] = None,
    before: AwareDatetime | None = None,
) -> Any:
    """`status=active`: all that still need somebody, the most urgent first. `q`: the number of a ticket, an order's code or a
    payment reference. `rider_id`: what a rider asked, and every request about an order that they carried (about the rider:
    `category=rider`). `before` turns the page. Alerts of the order watch only with `category=operations`."""
    return await c.support.list(
        principal,
        status,
        category=category,
        restaurant_id=restaurant_id,
        rider_id=rider_id,
        assigned_to=assigned_to,
        overdue=overdue,
        q=q,
        before=before,
    )


@router.get("/support/stats")
async def support_stats(
    c: Ctr, principal: CurrentPrincipal, days: Annotated[int, Query(ge=1, le=90)] = 30
) -> Any:
    """How fast tickets are answered and solved, and what they are about."""
    return await c.support.stats(principal, days)


@router.get("/support/people")
async def support_people(c: Ctr, principal: CurrentPrincipal) -> Any:
    """Who a ticket can be given to (`assigned_to`)."""
    return await c.people.colleagues(principal)


@router.get("/support/tickets/{ticket_id}")
async def ticket(ticket_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.support.get(principal, ticket_id)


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
async def update_ticket(ticket_id: str, data: TicketUpdate, c: Ctr, principal: CurrentPrincipal) -> Any:
    """Answer, note, take on, pass on, give money back or close; what is left out stays as it is."""
    return await c.support.update(principal, ticket_id, data)


@router.get("/vouchers")
async def promo_codes(c: Ctr, principal: CurrentPrincipal) -> list[Voucher]:
    return await c.admin.promo_codes(principal)


@router.get("/vouchers/shops")
async def promo_code_shops(c: Ctr, principal: CurrentPrincipal) -> list[dict[str, str]]:
    return await c.admin.promo_code_shops(principal)


@router.put("/vouchers/{code}")
async def save_promo_code(code: str, data: PromoCodeInput, c: Ctr, principal: CurrentPrincipal) -> Voucher:
    return await c.admin.save_promo_code(principal, code, data)
