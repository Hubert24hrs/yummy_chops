"""Yummy Chops Partner (restaurant dashboard) endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime, BaseModel, Field

from ...domain.hours import SoldOutFor
from ...domain.order_state import OrderStatus
from ...services.business import BankInput, BranchInput, BranchUpdate
from ...services.catalog import ItemInput, OptionGroupInput, RestaurantSettingsInput, own_shop
from ...services.changes import SoldOutInput
from ...services.menu_tools import TEMPLATE, MenuImportInput, PhotoInput
from ...services.support import TicketText
from ..deps import Ctr, CurrentPrincipal, limit
from ..serializers import shop_view

router = APIRouter(prefix="/v1/partner", tags=["partner"])


# ---- the business: its unique ID, branches and bank account (docs/adr/0028-business-branches-and-split-payments.md)
class ClaimInput(BaseModel):
    restaurant_id: str = Field(min_length=1, max_length=64)


@router.get("/business")
async def my_business(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.businesses.mine(principal)


@router.post("/business", status_code=201)
async def claim_business(data: ClaimInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.businesses.claim(principal, data.restaurant_id)


@router.post("/business/{business_id}/branches", status_code=201)
async def add_branch(business_id: str, data: BranchInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.businesses.add_branch(principal, business_id, data)


@router.put("/business/{business_id}/branches/{restaurant_id}")
async def update_branch(
    business_id: str, restaurant_id: str, data: BranchUpdate, c: Ctr, principal: CurrentPrincipal
) -> Any:
    return await c.businesses.update_branch(principal, business_id, restaurant_id, data)


@router.get("/banks")
async def banks(c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.businesses.banks()


@router.put("/business/{business_id}/bank", dependencies=[Depends(limit("bank_account"))])
async def connect_bank(business_id: str, data: BankInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.businesses.connect_bank(principal, business_id, data)


class AcceptInput(BaseModel):
    prep_minutes: int = Field(ge=1, le=180)


class RejectInput(BaseModel):
    reason: str = Field(min_length=3, max_length=300)
    sold_out_item_ids: list[str] = Field(default_factory=list, max_length=100)


class MoreTimeInput(BaseModel):
    minutes: int = Field(ge=1, le=60)
    ready_by: AwareDatetime | None = (
        None  # the order's `ready_by` on the screen, so that two presses count once
    )


class ReadyInput(BaseModel):
    # Positions in `lines` of the items somebody ticked while they packed the order.
    checked_lines: list[Annotated[int, Field(ge=0, le=500)]] | None = Field(default=None, max_length=200)


class CodeInput(BaseModel):
    code: str = Field(pattern=r"^\d{4}$")


class AvailabilityInput(BaseModel):
    available: bool
    until: SoldOutFor = "changed"  # sold out until somebody changes it, or only for today


class StockInput(BaseModel):
    left: int | None = Field(ge=0, le=100_000)


class AcceptingInput(BaseModel):
    accepting: bool
    minutes: Literal[15, 30, 60, 120] | None = None  # with `accepting: false`: a pause that ends by itself


class CategoriesInput(BaseModel):
    names: list[str] = Field(min_length=1, max_length=40)


@router.get("/restaurants")
async def my_restaurants(c: Ctr, principal: CurrentPrincipal) -> list[dict[str, Any]]:
    ids = list(principal.restaurant_roles)
    await c.notifier.remember_shops(principal.uid, ids)
    found = await c.repos.restaurants.get_many(ids)
    return [
        {"restaurant": own_shop(found[i]), "role": principal.restaurant_roles[i]} for i in ids if i in found
    ]


@router.get("/restaurants/{restaurant_id}/menu")
async def menu(restaurant_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.catalog.menu_for_partner(principal, restaurant_id)


@router.put("/restaurants/{restaurant_id}/categories")
async def set_categories(
    restaurant_id: str, data: CategoriesInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    return await c.catalog.set_categories(principal, restaurant_id, data.names)


@router.post("/restaurants/{restaurant_id}/items", status_code=201)
async def create_item(restaurant_id: str, data: ItemInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.catalog.create_item(principal, restaurant_id, data)


@router.put("/restaurants/{restaurant_id}/items/{item_id}")
async def update_item(
    restaurant_id: str, item_id: str, data: ItemInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    return await c.catalog.update_item(principal, restaurant_id, item_id, data)


@router.put("/restaurants/{restaurant_id}/items/{item_id}/stock")
async def set_stock(
    restaurant_id: str, item_id: str, data: StockInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    """How many there are: orders take from it, and at 0 the item is sold out. `null`: the shop does not count them."""
    return await c.catalog.set_stock(principal, restaurant_id, item_id, data.left)


@router.patch("/restaurants/{restaurant_id}/items/{item_id}/availability")
async def item_availability(
    restaurant_id: str, item_id: str, data: AvailabilityInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    return await c.catalog.set_item_availability(
        principal, restaurant_id, item_id, data.available, data.until
    )


@router.delete("/restaurants/{restaurant_id}/items/{item_id}", status_code=204)
async def delete_item(restaurant_id: str, item_id: str, c: Ctr, principal: CurrentPrincipal) -> None:
    await c.catalog.delete_item(principal, restaurant_id, item_id)


@router.post(
    "/restaurants/{restaurant_id}/items/{item_id}/photo", dependencies=[Depends(limit("menu_photo"))]
)
async def item_photo(
    restaurant_id: str, item_id: str, data: PhotoInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    return await c.menu_tools.set_photo(principal, restaurant_id, item_id, data.data)


@router.delete("/restaurants/{restaurant_id}/items/{item_id}/photo")
async def remove_item_photo(restaurant_id: str, item_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.menu_tools.remove_photo(principal, restaurant_id, item_id)


@router.post("/restaurants/{restaurant_id}/menu/import", dependencies=[Depends(limit("menu_import"))])
async def import_menu(restaurant_id: str, data: MenuImportInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.menu_tools.import_menu(principal, restaurant_id, data)


@router.get("/menu-template.csv")
async def menu_template() -> Response:
    return Response(
        content=TEMPLATE,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="yummy-chops-menu-template.csv"'},
    )


@router.post("/restaurants/{restaurant_id}/option-groups", status_code=201)
async def create_group(
    restaurant_id: str, data: OptionGroupInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    return await c.catalog.upsert_option_group(principal, restaurant_id, data)


@router.put("/restaurants/{restaurant_id}/option-groups/{group_id}")
async def update_group(
    restaurant_id: str, group_id: str, data: OptionGroupInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    return await c.catalog.upsert_option_group(principal, restaurant_id, data, group_id)


@router.patch("/restaurants/{restaurant_id}/option-groups/{group_id}/choices/{choice_id}")
async def choice_availability(
    restaurant_id: str,
    group_id: str,
    choice_id: str,
    data: AvailabilityInput,
    c: Ctr,
    principal: CurrentPrincipal,
) -> Any:
    """One choice of a group has run out ("no more chicken"), or is there again. Kitchen staff may do this."""
    return await c.catalog.set_choice_availability(
        principal, restaurant_id, group_id, choice_id, data.available, data.until
    )


@router.patch("/restaurants/{restaurant_id}/settings")
async def update_settings(
    restaurant_id: str, data: RestaurantSettingsInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    return await c.catalog.update_settings(principal, restaurant_id, data)


@router.put("/restaurants/{restaurant_id}/accepting")
async def set_accepting(restaurant_id: str, data: AcceptingInput, c: Ctr, principal: CurrentPrincipal) -> Any:
    """Open or closed for orders; with `minutes` a pause that ends by itself."""
    return await c.catalog.set_accepting_orders(principal, restaurant_id, data.accepting, data.minutes)


@router.get("/restaurants/{restaurant_id}/orders")
async def restaurant_orders(
    restaurant_id: str,
    c: Ctr,
    principal: CurrentPrincipal,
    status: Annotated[list[OrderStatus] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[dict[str, Any]]:
    orders = await c.orders.list_for_restaurant(principal, restaurant_id, status, limit)
    codes = await c.orders.pickup_codes(orders)
    views = [{**shop_view(o), "pickup_code": codes.get(o.id)} for o in orders]
    # The rider coming for the order or carrying it: who, their number and, while they are coming, about how many
    # minutes away (docs/adr/0028-business-branches-and-split-payments.md).
    riding = {o.rider_id for o in orders if o.rider_id and o.status in RIDER_ON_THE_WAY}
    if not riding:
        return views
    riders = await c.repos.riders.get_many(sorted(riding))
    cfg = await c.repos.get_pricing_config()
    now = datetime.now(UTC)
    for view, order in zip(views, orders, strict=True):
        rider = riders.get(order.rider_id or "") if order.status in RIDER_ON_THE_WAY else None
        if rider is None:
            continue
        minutes = None
        at = rider.last_location
        # Only from a recent location (the age dispatch trusts): an old one gives no estimate, not a wrong one.
        recent = rider.last_location_at is not None and (
            (now - rider.last_location_at).total_seconds() <= c.dispatch.cfg.max_location_age_seconds
        )
        if order.status == OrderStatus.RIDER_ASSIGNED and at is not None and recent:
            minutes = c.maps.estimate(at, order.restaurant_location, cfg).duration_minutes
        view["rider"] = {
            "name": rider.name,
            "phone": rider.phone,
            "eta_minutes": minutes,
            "verified": rider.verified_at is not None,
        }
    return views


RIDER_ON_THE_WAY = (OrderStatus.RIDER_ASSIGNED, OrderStatus.PICKED_UP, OrderStatus.IN_TRANSIT)


async def _answer(c: Any, order: Any) -> dict[str, Any]:
    return {**shop_view(order), "pickup_code": (await c.orders.pickup_codes([order])).get(order.id)}


async def _restaurant_order(c: Any, principal: Any, restaurant_id: str, order_id: str) -> None:
    order = await c.orders.get_for(principal, order_id)
    if order.restaurant_id != restaurant_id:
        from ...errors import NotFound

        raise NotFound("Order not found")


@router.post("/restaurants/{restaurant_id}/orders/{order_id}/accept")
async def accept(
    restaurant_id: str, order_id: str, data: AcceptInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    await _restaurant_order(c, principal, restaurant_id, order_id)
    return await _answer(c, await c.orders.accept(principal, order_id, data.prep_minutes))


@router.post("/restaurants/{restaurant_id}/orders/{order_id}/more-time")
async def more_time(
    restaurant_id: str, order_id: str, data: MoreTimeInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    """The order takes longer than the shop said: its customer and its rider hear of the new time."""
    await _restaurant_order(c, principal, restaurant_id, order_id)
    return await _answer(c, await c.orders.more_time(principal, order_id, data.minutes, data.ready_by))


@router.post("/restaurants/{restaurant_id}/orders/{order_id}/reject")
async def reject(
    restaurant_id: str, order_id: str, data: RejectInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    """The shop can't fulfil it: when it arrives, or later on until a rider collected it. The customer gets all their money
    back. `sold_out_item_ids`: what it has no more of; those items are switched off on the menu."""
    await _restaurant_order(c, principal, restaurant_id, order_id)
    return await _answer(
        c,
        await c.orders.reject(principal, order_id, data.reason, sold_out_item_ids=data.sold_out_item_ids),
    )


@router.post("/restaurants/{restaurant_id}/orders/{order_id}/changes")
async def sold_out(
    restaurant_id: str, order_id: str, data: SoldOutInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    """Something of the order is sold out. The customer is asked what to do (`replacement`: what the shop offers instead),
    or it comes off the order at once when they said so at checkout; either way what they don't get is paid back. The
    order can't be marked ready while they choose."""
    await _restaurant_order(c, principal, restaurant_id, order_id)
    return await _answer(c, await c.changes.report(principal, order_id, data))


@router.delete("/restaurants/{restaurant_id}/orders/{order_id}/changes/{change_id}")
async def found_after_all(
    restaurant_id: str, order_id: str, change_id: str, c: Ctr, principal: CurrentPrincipal
) -> Any:
    """The shop has it after all, and the customer has not chosen yet: the order stays as it was."""
    await _restaurant_order(c, principal, restaurant_id, order_id)
    return await _answer(c, await c.changes.take_back(principal, order_id, change_id))


@router.post("/restaurants/{restaurant_id}/orders/{order_id}/preparing")
async def preparing(restaurant_id: str, order_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    await _restaurant_order(c, principal, restaurant_id, order_id)
    return await _answer(c, await c.orders.mark_preparing(principal, order_id))


@router.post("/restaurants/{restaurant_id}/orders/{order_id}/ready")
async def ready(
    restaurant_id: str,
    order_id: str,
    c: Ctr,
    principal: CurrentPrincipal,
    data: ReadyInput | None = None,
) -> Any:
    await _restaurant_order(c, principal, restaurant_id, order_id)
    checked = data.checked_lines if data else None
    return await _answer(c, await c.orders.mark_ready(principal, order_id, checked_lines=checked))


@router.post("/restaurants/{restaurant_id}/orders/{order_id}/handover")
async def handover(
    restaurant_id: str, order_id: str, data: CodeInput, c: Ctr, principal: CurrentPrincipal
) -> Any:
    await _restaurant_order(c, principal, restaurant_id, order_id)
    c.rate_limiter.check(f"code:{principal.uid}", capacity=5, refill_per_second=0.02)
    return await _answer(c, await c.orders.complete_pickup(principal, order_id, data.code))


@router.get("/restaurants/{restaurant_id}/complaints")
async def complaints(restaurant_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    """What customers reported about the shop's orders, without who they are."""
    return await c.support.complaints(principal, restaurant_id)


@router.post(
    "/restaurants/{restaurant_id}/complaints/{ticket_id}/reply",
    dependencies=[Depends(limit("support_message"))],
)
async def answer_complaint(
    restaurant_id: str, ticket_id: str, data: TicketText, c: Ctr, principal: CurrentPrincipal
) -> Any:
    """What happened, in the shop's words. Our team reads it."""
    return await c.support.shop_reply(principal, restaurant_id, ticket_id, data)


@router.get("/restaurants/{restaurant_id}/analytics")
async def analytics(
    restaurant_id: str, c: Ctr, principal: CurrentPrincipal, days: Annotated[int, Query(ge=1, le=90)] = 14
) -> Any:
    return await c.analytics.restaurant(principal, restaurant_id, days)


@router.get("/restaurants/{restaurant_id}/settlements")
async def settlements(restaurant_id: str, c: Ctr, principal: CurrentPrincipal) -> Any:
    return await c.admin.list_settlements(principal, restaurant_id)
