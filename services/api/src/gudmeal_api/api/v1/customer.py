"""Authenticated customer endpoints: profile, quotes, orders, payments, reviews, support, meal plans."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from ...domain.changes import Answer
from ...domain.geo import GeoPoint
from ...domain.models import DeliveryAddress, ParcelQuote, ParcelQuoteRequest, QuoteRequest
from ...domain.notices import PhoneApp
from ...errors import ItemUnavailable, NotFound, PermissionDenied, ValidationFailed
from ...security.rbac import Permission
from ...services.discover import DiscoverSection, DiscoverService
from ...services.engagement import (
    MealPlanInput,
    ProfileUpdate,
    RestaurantApplicationInput,
    ReviewInput,
    RiderApplicationInput,
)
from ...services.menu_tools import PhotoInput
from ...services.payments import GatewayName
from ...services.refunds import RefundAccount
from ...services.support import AnswerReport, TicketInput, TicketRating, TicketReason, TicketText
from ..deps import Ctr, CurrentPrincipal, limit, run_idempotent
from ..serializers import (
    about_a_kilometre,
    customer_view,
    event_view,
    order_view,
    quote_view,
    rider_of,
    team_event_view,
)

router = APIRouter(prefix="/v1", tags=["customer"])
IdemKey = Annotated[str | None, Header(alias="Idempotency-Key")]


class ChangeAnswerInput(BaseModel):
    answer: Answer


class CreateOrderInput(BaseModel):
    quote_id: str
    contact_phone: str | None = Field(default=None, max_length=20)
    channel: Literal["app", "web", "ai_agent", "whatsapp"] = "app"


class CreateParcelInput(BaseModel):
    quote_id: str
    channel: Literal["app", "web", "ai_agent", "whatsapp"] = "app"


def parcel_quote_view(quote: ParcelQuote) -> dict[str, Any]:
    data = quote.model_dump(mode="json")
    data.pop("settlement", None)  # rider pay and margins are internal
    return data


class CheckoutInput(BaseModel):
    provider: GatewayName | None = None  # None: the default gateway, or the backup when it is down


class MultiCheckoutInput(CheckoutInput):
    # A mixed cart: the customer's orders, one per shop, paid with one payment (ADR-0030).
    order_ids: list[str] = Field(min_length=1, max_length=10)


class InstructionsInput(BaseModel):
    """What is left out stays as it is; an empty text clears the instructions."""

    instructions: str | None = Field(default=None, max_length=300)
    contact_phone: str | None = Field(default=None, max_length=20)
    estate: str | None = Field(default=None, max_length=80)
    building: str | None = Field(default=None, max_length=80)
    gate: str | None = Field(default=None, max_length=120)


class ReasonInput(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class VerifyInput(BaseModel):
    reference: str = Field(min_length=6, max_length=100)


class FavouriteInput(BaseModel):
    favourite: bool


class ForgetDeviceInput(BaseModel):
    # Google's name for one installed app: any text it likes, so its form is not checked.
    installation_id: str = Field(min_length=10, max_length=4096)


class DeviceInput(ForgetDeviceInput):
    app: PhoneApp
    platform: Literal["android", "ios", "web"]

    @model_validator(mode="after")
    def _belong_together(self) -> DeviceInput:
        if (self.app == PhoneApp.SHOP) != (self.platform == "web"):
            raise ValueError("Only the shops' website is told in a browser")
        return self


class ReadInput(BaseModel):
    ids: list[str] | None = Field(default=None, max_length=100)
    app: PhoneApp | None = None


class DeviceProblemInput(BaseModel):
    app: PhoneApp
    platform: Literal["android", "ios", "web"]
    reason: str = Field(min_length=1, max_length=300)


class ReorderInput(BaseModel):
    delivery_address: DeliveryAddress | None = None
    cart_only: bool = False  # for the cart, where people change things before they ask for a price


# ---------------------------------------------------------------- identity & profile ------------
@router.get("/me")
async def me(c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    await c.people.seen(principal)
    return {
        "uid": principal.uid,
        "email": principal.email,
        "phone": principal.phone,
        "name": principal.name,
        "roles": sorted(principal.roles),
        "restaurant_roles": dict(principal.restaurant_roles),
        "permissions": sorted(p.value for p in principal.permissions()),
    }


@router.get("/me/profile")
async def get_profile(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.profiles.get(principal)


@router.patch("/me/profile")
async def update_profile(data: ProfileUpdate, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.profiles.update(principal, data)


@router.get("/me/addresses")
async def list_addresses(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.profiles.addresses(principal)


@router.post("/me/addresses", status_code=201)
async def add_address(data: DeliveryAddress, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.profiles.save_address(principal, data)


@router.put("/me/addresses/{address_id}")
async def update_address(address_id: str, data: DeliveryAddress, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.profiles.save_address(principal, data, address_id)


@router.delete("/me/addresses/{address_id}", status_code=204)
async def delete_address(address_id: str, c: Ctr, principal: CurrentPrincipal) -> None:
    await c.profiles.delete_address(principal, address_id)


@router.put("/me/favourites/{restaurant_id}")
async def set_favourite(restaurant_id: str, data: FavouriteInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.profiles.toggle_favourite(principal, restaurant_id, data.favourite)


@router.post("/me/devices", status_code=204)
async def register_device(data: DeviceInput, c: Ctr, principal: CurrentPrincipal) -> None:
    """This phone may be sent the signed-in person's notices (ADR-0037). The apps say so at every start, and again when
    they come back to the front. So does the shops' website, in a browser that may show notices."""
    shops = principal.restaurant_roles if data.app == PhoneApp.SHOP else ()
    if data.app == PhoneApp.SHOP and not shops:
        raise PermissionDenied("This account does not work in a shop")
    await c.notifier.register_phone(principal.uid, data.app, data.platform, data.installation_id, shops)


@router.post("/me/devices/forget", status_code=204)
async def forget_device(data: ForgetDeviceInput, c: Ctr, principal: CurrentPrincipal) -> None:
    """Signing out: no more notices to this phone. (The ID travels in the body because addresses are logged.)"""
    await c.notifier.forget_phone(principal.uid, data.installation_id)


@router.post("/me/devices/problem", status_code=204)
async def device_problem(data: DeviceProblemInput, c: Ctr, principal: CurrentPrincipal) -> None:
    """Google gives the app no address on this phone, so notices cannot reach it. Our log is where we see why."""
    c.notifier.phone_problem(principal.uid, data.app, data.platform, data.reason)


@router.get("/me/export", dependencies=[Depends(limit("export"))])
async def export_data(c: Ctr, principal: CurrentPrincipal) -> Any:
    """A copy of somebody's own data (NDPA)."""
    uid = principal.uid
    return {
        **await c.profiles.export(principal),
        "orders": [customer_view(o) for o in await c.orders.all_of_customer(uid)],
        "group_orders": await c.groups.of_member(uid),
        "refunds": await c.refunds.all_of_payer(uid),
    }


@router.get("/me/deletion-check", status_code=204)
async def deletion_check(c: Ctr, principal: CurrentPrincipal) -> None:
    """Whether the account could be deleted now: 204, or the 409 that DELETE /v1/me would answer. Asked before the
    app and the website erase the chats with Yummy, which live in another service."""
    await c.profiles.assert_can_delete(principal)


@router.delete("/me", dependencies=[Depends(limit("account_delete"))])
async def delete_account(c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    """Delete the signed-in customer's account (Google Play's account deletion rule; ADR-0035). 409 with a
    plain-English reason when it cannot be done yet (an unfinished order, a work role)."""
    return await c.profiles.delete_account(principal)


@router.post("/me/closure-request", status_code=201, dependencies=[Depends(limit("support"))])
async def request_closure(c: Ctr, principal: CurrentPrincipal) -> Any:
    """Riders, shops and the team, whose accounts DELETE /v1/me refuses, ask customer care to close theirs."""
    return await c.support.request_closure(principal)


@router.get("/me/notifications")
async def notifications(c: Ctr, principal: CurrentPrincipal, app: PhoneApp | None = None) -> Any:
    """The latest 50 notices; with `app` only those that belong there (a rider orders food too)."""
    return await c.notifier.inbox(principal.uid, app)


@router.get("/me/notifications/unread")
async def unread_notifications(
    c: Ctr, principal: CurrentPrincipal, app: PhoneApp | None = None
) -> dict[str, int]:
    """How many have not been opened yet, counted up to 100: for the dot on the bell."""
    return {"unread": await c.notifier.unread(principal.uid, app)}


@router.post("/me/notifications/read")
async def read_notifications(data: ReadInput, c: Ctr, principal: CurrentPrincipal) -> dict[str, int]:
    """These notices were seen; without `ids` all of them."""
    return {"unread": await c.notifier.mark_read(principal.uid, data.ids, data.app)}


@router.get("/me/for-you")
async def for_you(
    c: Ctr,
    principal: CurrentPrincipal,
    city: Annotated[str | None, Query(max_length=30)] = None,
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
    limit: Annotated[int, Query(ge=1, le=12)] = 6,
) -> DiscoverSection:
    """Dishes for this customer, for the top of Discover: what they order again, their favourite shops, the kinds of food
    they named. Empty once they switched it off (`personalisation_consent`)."""
    if (lat is None) != (lng is None):
        raise ValidationFailed("Provide both lat and lng")
    here = GeoPoint(lat=lat, lng=lng) if lat is not None and lng is not None else None
    discover = DiscoverService(c.repos, c.catalog)
    return await discover.for_you(principal.uid, city=city, location=here, limit=limit)


# ---------------------------------------------------------------- quotes & orders ---------------
@router.post("/quotes", status_code=201, dependencies=[Depends(limit("quote"))])
async def create_quote(req: QuoteRequest, c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    return quote_view(await c.quotes.create_quote(principal, req))


@router.get("/quotes/{quote_id}")
async def get_quote(quote_id: str, c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    return quote_view(await c.quotes.get_quote(principal, quote_id))


@router.post("/orders", status_code=201, dependencies=[Depends(limit("order_create"))])
async def create_order(
    data: CreateOrderInput, c: Ctr, principal: CurrentPrincipal, idempotency_key: IdemKey = None
) -> JSONResponse:
    async def run() -> dict[str, Any]:
        order = await c.orders.create_from_quote(
            principal, data.quote_id, channel=data.channel, contact_phone=data.contact_phone
        )
        return order_view(order, principal)

    return await run_idempotent(
        c,
        scope=f"orders.create:{principal.uid}",
        key=idempotency_key,
        payload=data.model_dump(),
        fn=run,
        success_status=201,
    )


@router.post("/parcels/quotes", status_code=201, dependencies=[Depends(limit("quote"))])
async def create_parcel_quote(req: ParcelQuoteRequest, c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    return parcel_quote_view(await c.parcels.create_quote(principal, req))


@router.get("/parcels/quotes/{quote_id}")
async def get_parcel_quote(quote_id: str, c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    return parcel_quote_view(await c.parcels.get_quote(principal, quote_id))


@router.post("/parcels", status_code=201, dependencies=[Depends(limit("order_create"))])
async def create_parcel(
    data: CreateParcelInput, c: Ctr, principal: CurrentPrincipal, idempotency_key: IdemKey = None
) -> JSONResponse:
    async def run() -> dict[str, Any]:
        order = await c.orders.create_parcel_order(
            principal, data.quote_id, parcels=c.parcels, channel=data.channel
        )
        return order_view(order, principal)

    return await run_idempotent(
        c,
        scope=f"parcels.create:{principal.uid}",
        key=idempotency_key,
        payload=data.model_dump(),
        fn=run,
        success_status=201,
    )


@router.get("/me/order-summary")
async def my_order_summary(c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    """Totals across all of the customer's paid orders (used by the Orders tab and Yummy)."""
    return await c.orders.summary_for_customer(principal.uid)


@router.get("/orders")
async def my_orders(
    c: Ctr, principal: CurrentPrincipal, limit_: Annotated[int, Query(alias="limit", ge=1, le=100)] = 20
) -> list[dict[str, Any]]:
    return [order_view(o, principal) for o in await c.orders.list_for_customer(principal.uid, limit_)]


@router.get("/orders/{order_id}")
async def get_order(order_id: str, c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    return order_view(await c.orders.get_for(principal, order_id), principal)


@router.get("/orders/{order_id}/events")
async def order_events(order_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    order = await c.orders.get_for(principal, order_id)
    events = await c.orders.events(principal, order_id)
    if order.customer_id == principal.uid:
        reader: Literal["customer", "shop", "rider"] = "customer"
    elif principal.can(Permission.ORDERS_READ_ALL):
        return [team_event_view(e, order) for e in events]
    else:
        reader = "shop" if principal.can_on_restaurant(order.restaurant_id, "orders") else "rider"
    return [view for e in events if (view := event_view(e, order, reader)) is not None]


@router.get("/orders/{order_id}/codes")
async def order_codes(order_id: str, c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    return await c.orders.customer_codes(principal, order_id)


LIVE_STATUSES = ("rider_assigned", "picked_up", "in_transit")


@router.get("/orders/{order_id}/tracking")
async def order_tracking(order_id: str, c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    """Live delivery map data. The rider's position is only shared while they are on this delivery."""
    order = await c.orders.get_for(principal, order_id)
    tracking = await c.repos.get_tracking(order_id) or {}
    if tracking.get("rider_id") != order.rider_id:
        tracking = {}  # of a rider who does not bring it any more
    underway = order.status.value in LIVE_STATUSES
    # Counted down between two positions, so that it says the same as the time of arrival. Without news of the rider for
    # some minutes nobody knows: "1 minute" for a quarter of an hour would not be true.
    now, seen = datetime.now(UTC), tracking.get("updated_at")
    fresh = seen is not None and (now - seen).total_seconds() <= c.dispatch.cfg.max_location_age_seconds
    arrives_at = tracking.get("arrives_at") if underway and fresh else None
    minutes = tracking.get("eta_minutes") if underway and fresh else None
    if arrives_at is not None:
        minutes = max(1, round((arrives_at - now).total_seconds() / 60))
    # A shop sees how the delivery is going, but not where the rider is or the customer's exact pin (ADR-0028). A rider
    # knows people's doors only as long as they are on their way there.
    sees_map = (
        principal.uid == order.customer_id
        or principal.can(Permission.ORDERS_READ_ALL)
        or (principal.uid == order.rider_id and underway)
    )
    pickup = order.restaurant_location if sees_map or not order.is_parcel else about_a_kilometre(order)
    live = sees_map and underway and tracking.get("active", True)
    return {
        "order_id": order.id,
        "status": order.status.value,
        "rider_name": order.rider_name,
        "rider": rider_of(order),
        "phase": tracking.get("phase") if underway else None,  # to_shop, at_shop, to_you
        "rider_location": tracking.get("rider_location") if live else None,
        "eta_minutes": minutes,
        "eta_source": tracking.get("eta_source") if underway else None,  # "google" (measured) or "estimate"
        "route_polyline": tracking.get("route_polyline") if live else None,  # current leg, Google format
        "updated_at": tracking.get("updated_at"),
        "estimated_delivery_at": order.estimated_delivery_at,
        "pickup_location": pickup,
        "dropoff_location": order.delivery_address.location if sees_map and order.delivery_address else None,
    }


@router.post("/orders/{order_id}/checkout", dependencies=[Depends(limit("checkout"))])
async def checkout(
    order_id: str, data: CheckoutInput, c: Ctr, principal: CurrentPrincipal, idempotency_key: IdemKey = None
) -> JSONResponse:
    async def run() -> dict[str, Any]:
        return await c.orders.checkout(
            principal, order_id, provider=data.provider, idempotency_key=str(idempotency_key)
        )

    return await run_idempotent(
        c, scope=f"orders.checkout:{order_id}", key=idempotency_key, payload=data.model_dump(), fn=run
    )


@router.post("/checkouts", dependencies=[Depends(limit("checkout"))])
async def checkout_many(
    data: MultiCheckoutInput, c: Ctr, principal: CurrentPrincipal, idempotency_key: IdemKey = None
) -> JSONResponse:
    """Pay for several orders (a mixed cart, one order per shop) with one payment."""

    async def run() -> dict[str, Any]:
        return await c.orders.checkout_many(
            principal, data.order_ids, provider=data.provider, idempotency_key=str(idempotency_key)
        )

    return await run_idempotent(
        c,
        scope=f"orders.checkout_many:{principal.uid}",
        key=idempotency_key,
        payload=data.model_dump(),
        fn=run,
    )


@router.patch("/orders/{order_id}/instructions", dependencies=[Depends(limit("order_change"))])
async def edit_instructions(
    order_id: str, data: InstructionsInput, c: Ctr, principal: CurrentPrincipal
) -> dict[str, Any]:
    """How the rider finds the customer, until the order is delivered. The rider who has it is told."""
    order = await c.orders.edit_instructions(principal, order_id, data.model_dump(exclude_none=True))
    return order_view(order, principal)


@router.post("/orders/{order_id}/changes/{change_id}", dependencies=[Depends(limit("order_change"))])
async def answer_change(
    order_id: str, change_id: str, data: ChangeAnswerInput, c: Ctr, principal: CurrentPrincipal
) -> dict[str, Any]:
    """Something is sold out: `accept` what the shop offers instead, `remove` it, or `cancel_order`. The order says what
    each of them pays back (`changes[].choices`)."""
    return order_view(await c.changes.answer(principal, order_id, change_id, data.answer), principal)


@router.post("/orders/{order_id}/cancel", dependencies=[Depends(limit("order_change"))])
async def cancel_order(
    order_id: str, data: ReasonInput, c: Ctr, principal: CurrentPrincipal
) -> dict[str, Any]:
    return order_view(await c.orders.cancel_by_customer(principal, order_id, data.reason), principal)


@router.post("/orders/{order_id}/dispute", dependencies=[Depends(limit("order_change"))])
async def dispute_order(
    order_id: str, data: ReasonInput, c: Ctr, principal: CurrentPrincipal
) -> dict[str, Any]:
    """It never came. The order goes under review, and a request with their words is opened by itself."""
    return order_view(await c.support.never_came(principal, order_id, data.reason or ""), principal)


@router.get("/orders/{order_id}/photo")
async def delivery_photo(order_id: str, c: Ctr, principal: CurrentPrincipal) -> Response:
    """What the rider photographed at the door, if they did (`photo_at` in the order says so)."""
    data, content_type = await c.proofs.read(principal, order_id)
    return Response(content=data, media_type=content_type, headers={"Cache-Control": "private, no-store"})


@router.post("/orders/{order_id}/review", status_code=201, dependencies=[Depends(limit("review"))])
async def review_order(order_id: str, data: ReviewInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.reviews.create(principal, order_id, data)


@router.post("/orders/{order_id}/reorder", status_code=201, dependencies=[Depends(limit("quote"))])
async def reorder(order_id: str, data: ReorderInput, c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    """The same again: a new price for what is still sold, or (`cart_only`) the things to put into the cart. `missing`
    names what the shop no longer has."""
    order = await c.orders.get(order_id)
    if order.customer_id != principal.uid:
        raise NotFound("Order not found")
    lines, missing = await c.quotes.again(order)
    if data.cart_only:
        return {
            "restaurant_id": order.restaurant_id,
            "restaurant_name": order.restaurant_name,
            "vertical": order.vertical,
            "lines": lines,
            "missing": missing,
        }
    if not lines:
        raise ItemUnavailable("Nothing from this order is sold any more", details={"items": missing})
    req = QuoteRequest(
        restaurant_id=order.restaurant_id,
        lines=lines,
        fulfillment=order.fulfillment,
        delivery_address=data.delivery_address or order.delivery_address,
    )
    return {**quote_view(await c.quotes.create_quote(principal, req)), "missing": missing}


# ---------------------------------------------------------------- payments --------------------
@router.post("/payments/verify", dependencies=[Depends(limit("payment_verify"))])
async def verify_payment(data: VerifyInput, c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    view = await c.payments.verify_for_customer(principal, data.reference)
    if view["purpose"] == "plus" and view["status"] == "succeeded":
        await c.membership.start_paid(principal.uid)
    view.pop("authorization_url", None)
    return view


@router.get("/orders/{order_id}/receipt")
async def order_receipt(order_id: str, c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    """The receipt of an order the customer paid for. `saved` says whether it is kept under "My receipts"
    (it is once the customer has printed it)."""
    return (await c.receipts.get(principal, order_id)).model_dump(mode="json")


@router.post("/orders/{order_id}/receipt")
async def print_receipt(order_id: str, c: Ctr, principal: CurrentPrincipal) -> dict[str, Any]:
    """The customer pressed PRINT: keep the receipt under "My receipts" and count the print."""
    return (await c.receipts.print(principal, order_id)).model_dump(mode="json")


@router.get("/receipts")
async def my_receipts(
    c: Ctr, principal: CurrentPrincipal, limit_: Annotated[int, Query(alias="limit", ge=1, le=100)] = 50
) -> list[dict[str, Any]]:
    """The receipts the customer has printed, newest first."""
    return [r.model_dump(mode="json") for r in await c.receipts.list(principal, limit_)]


@router.get("/orders/{order_id}/refunds")
async def order_refunds(order_id: str, c: Ctr, principal: CurrentPrincipal) -> list[dict[str, Any]]:
    """How the customer's refunds of an order are getting on: `status` is `reviewing`, `on_the_way`, `needs_details` (send
    the bank details), `paid_back` or `declined`; `text` says what comes next. In a group everybody sees their own."""
    return await c.refunds.of_payer(principal, order_id)


@router.post(
    "/orders/{order_id}/refunds/{refund_id}/bank-details", dependencies=[Depends(limit("bank_account"))]
)
async def refund_bank_details(
    order_id: str, refund_id: str, data: RefundAccount, c: Ctr, principal: CurrentPrincipal
) -> dict[str, Any]:
    """The account for a refund that `needs_details`. Without `confirm` only the name on the account comes back; with it
    the refund is sent there. We keep the bank and the last four digits."""
    return await c.refunds.account_of_payer(principal, order_id, refund_id, data)


@router.get("/banks")
async def banks(c: Ctr, principal: CurrentPrincipal) -> list[dict[str, str]]:
    return await c.businesses.banks()


@router.get("/orders/{order_id}/payments")
async def order_payments(order_id: str, c: Ctr, principal: CurrentPrincipal) -> list[dict[str, Any]]:
    order = await c.orders.get(order_id)
    if order.customer_id != principal.uid:
        raise NotFound("Order not found")
    return await c.payments.payments_for_order(order_id)


# ---------------------------------------------------------------- AI-facing helpers -----------
@router.post("/meal-plans", dependencies=[Depends(limit("meal_plan"))])
async def meal_plans(data: MealPlanInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.meal_plans.plan(principal, data)


# ---------------------------------------------------------------- support & onboarding --------
@router.post("/support/tickets", status_code=201, dependencies=[Depends(limit("support"))])
async def open_ticket(data: TicketInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.support.open(principal, data)


@router.post("/support/answer-reports", status_code=201, dependencies=[Depends(limit("support"))])
async def report_answer(data: AnswerReport, c: Ctr, principal: CurrentPrincipal) -> Any:
    """Report something Yummy, the AI assistant, wrote: it becomes a ticket for the team."""
    return await c.support.report_answer(principal, data)


@router.get("/support/tickets")
async def my_tickets(
    c: Ctr, principal: CurrentPrincipal, role: Literal["customer", "rider", "shop"] | None = None
) -> Any:
    """What they asked our team, the newest first. Somebody can order, ride and work in a shop: `role` keeps it apart."""
    return await c.support.mine(principal, role)


@router.get("/support/tickets/{ticket_id}")
async def my_ticket(ticket_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.support.one(principal, ticket_id)


@router.post("/support/tickets/{ticket_id}/reply", dependencies=[Depends(limit("support_message"))])
async def reply_to_ticket(ticket_id: str, data: TicketText, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.support.reply(principal, ticket_id, data)


@router.post(
    "/support/tickets/{ticket_id}/photos", status_code=201, dependencies=[Depends(limit("support_photo"))]
)
async def add_ticket_photo(ticket_id: str, data: PhotoInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """A photo of what is wrong: JPEG, PNG or WebP, at most 5 MB, up to four."""
    return await c.support.add_photo(principal, ticket_id, data.data)


@router.get("/support/tickets/{ticket_id}/photos/{number}")
async def ticket_photo(ticket_id: str, number: int, c: Ctr, principal: CurrentPrincipal) -> Response:
    """For whoever sent it and for our team."""
    data, content_type = await c.support.photo(principal, ticket_id, number)
    return Response(content=data, media_type=content_type, headers={"Cache-Control": "private, no-store"})


@router.post("/support/tickets/{ticket_id}/escalate", dependencies=[Depends(limit("support_message"))])
async def pass_ticket_on(ticket_id: str, data: TicketReason, c: Ctr, principal: CurrentPrincipal) -> Any:
    """To somebody more senior: it takes too long, or the answer did not help."""
    return await c.support.pass_on(principal, ticket_id, data)


@router.post("/support/tickets/{ticket_id}/reopen", dependencies=[Depends(limit("support_message"))])
async def reopen_ticket(ticket_id: str, data: TicketText, c: Ctr, principal: CurrentPrincipal) -> Any:
    """It is not solved after all."""
    return await c.support.reopen(principal, ticket_id, data)


@router.post("/support/tickets/{ticket_id}/rating", dependencies=[Depends(limit("support_message"))])
async def rate_ticket(ticket_id: str, data: TicketRating, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.support.rate(principal, ticket_id, data)


@router.post("/applications/restaurant", status_code=201, dependencies=[Depends(limit("application"))])
async def apply_restaurant(data: RestaurantApplicationInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.applications.submit(principal, "restaurant", data)


@router.post("/applications/rider", status_code=201, dependencies=[Depends(limit("application"))])
async def apply_rider(data: RiderApplicationInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.applications.submit(principal, "rider", data)


@router.get("/applications/mine")
async def my_applications(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.applications.mine(principal)
