"""Role-aware views of domain objects — each audience sees only what it needs."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ..domain.logistics import WAYBILL_STEPS, stage_label, stage_step
from ..domain.models import DeliveryAssignment, Order, Quote
from ..domain.order_state import OrderStatus, progress_label
from ..security.rbac import Permission, Principal


def _progress(order: Order) -> dict[str, Any]:
    if order.waybill is not None and order.waybill.stage is not None:
        called_off = order.status in (
            OrderStatus.REFUND_PENDING,
            OrderStatus.REFUNDED,
            OrderStatus.CANCELLED,
            OrderStatus.DISPUTED,  # stopped while staff look into it
        )
        return {
            "step": -1 if called_off else stage_step(order.waybill),
            "total_steps": len(WAYBILL_STEPS),
            "label": progress_label(order.status, "waybill")[1] if called_off else stage_label(order.waybill),
            "steps": list(WAYBILL_STEPS),
        }
    step, label = progress_label(order.status, order.vertical.value)
    if order.status == OrderStatus.PAID and order.release_at is not None:
        label = "Scheduled"  # a paid shop order that waits for its time
    return {"step": step, "total_steps": 5, "label": label}


def _area_only(place: dict[str, Any]) -> dict[str, Any]:
    """An address without the door: the same fields (the apps read them all), the point to about a kilometre."""
    point = place["location"]
    return {
        **place,
        "line1": place.get("area") or place.get("city") or "",
        "location": {"lat": round(point["lat"], 2), "lng": round(point["lng"], 2)},
        **({"label": ""} if "label" in place else {}),  # a package's is the recipient's name
        **{k: None for k in ("instructions", "place_id") if k in place},
    }


def order_view(order: Order, principal: Principal) -> dict[str, Any]:
    data = order.model_dump(mode="json")
    data["progress"] = _progress(order)
    if principal.can(Permission.ORDERS_READ_ALL):
        data["audience"] = "staff"
        return data
    data.pop("dispatch_due_at", None)
    if order.customer_id == principal.uid:
        data.pop("settlement", None)
        data["audience"] = "customer"
        return data
    if principal.can_on_restaurant(order.restaurant_id, "orders"):
        settlement = data.pop("settlement")
        data.pop("customer_phone", None)
        addr = data.get("delivery_address")
        if addr:
            data["delivery_address"] = {"area": addr.get("area"), "city": addr.get("city")}
        data["restaurant_earning_kobo"] = settlement["restaurant_earning_kobo"]
        data["commission_kobo"] = settlement["commission_kobo"]
        data["audience"] = "restaurant"
        return data
    if order.rider_id == principal.uid:
        return rider_view(order)
    raise PermissionError("no view")  # callers must check access first


def offer_view(offer: DeliveryAssignment, now: datetime) -> dict[str, Any]:
    """A job as the rider who is asked sees it. `expires_in_seconds` is how long it has left by the server's clock: apps
    count down from it, so a phone (or server) whose clock is wrong still shows the right time to answer."""
    return {
        **offer.model_dump(
            mode="json",
            exclude={
                "score",
                "attempt",
                "by_notice",
                "unseen",
                "decline_reason",
                "responded_at",
                "dropoff",
            },
        ),
        "expires_in_seconds": max(0, int((offer.expires_at - now).total_seconds())),
    }


def rider_view(order: Order) -> dict[str, Any]:
    """What the rider of an order needs. The rider endpoints always answer with this one: a rider may also be the
    customer, on the shop's staff or on ours, and `order_view` would show them the order as that person."""
    data = order.model_dump(mode="json")
    data["progress"] = _progress(order)
    parcel = order.parcel
    address = data["delivery_address"]
    # Who to meet, where and on what number: only while the job is in progress. Finished jobs in the rider's
    # history keep the area they went to.
    on_the_job = order.status in (
        OrderStatus.RIDER_ASSIGNED,
        OrderStatus.PICKED_UP,
        OrderStatus.IN_TRANSIT,
    )
    if address is not None:
        # The number given at checkout, else the account's own.
        address = (
            {**address, "contact_phone": address.get("contact_phone") or order.customer_phone}
            if on_the_job
            else _area_only(address) | {"contact_phone": None}
        )
    collect_at = {k: data[k] for k in ("restaurant_name", "restaurant_address", "restaurant_location")}
    ends = {} if parcel is None else {end: data["parcel"][end] for end in ("pickup", "dropoff")}
    if parcel is not None and not on_the_job:
        ends = {end: _area_only(stop) | {"name": "", "phone": ""} for end, stop in ends.items()}
        start = ends["pickup"]  # a package is collected from a person, not from a shop
        collect_at = {
            # A waybill's rider job is named after the waybill, a package after its sender.
            "restaurant_name": order.restaurant_name if order.is_leg else "Package",
            "restaurant_address": start["line1"],
            "restaurant_location": start["location"],
        }
    return {
        "id": order.id,
        "short_code": order.short_code,
        "vertical": order.vertical.value,
        "status": order.status.value,
        "progress": data["progress"],
        "fulfillment": order.fulfillment.value,
        **collect_at,
        "trip_id": order.trip_id,  # orders of one mixed cart collected in one trip (ADR-0031)
        "customer_name": order.customer_name
        if on_the_job
        else (order.customer_name or "").split(" ")[0] or None,
        "delivery_address": address,
        "items": [{"name": ln.name, "quantity": ln.quantity} for ln in order.lines],
        "rider_pay_kobo": order.settlement.rider_pay_kobo,
        # Cash to take at the door (pay on delivery and/or the sender's COD amount); 0 when prepaid.
        "payment_method": "cash" if order.is_pay_on_delivery else "prepaid",
        # Waybill rider jobs: first mile ends at a hub (staff confirm the hand-over), last mile at the door.
        "leg_kind": order.leg_kind,
        "hub_handover": order.leg_kind == "first_mile",
        "collect_cash_kobo": order.cash_to_collect_kobo,
        "cash_collected_at": data["cash_collected_at"],
        "ready_at": data["ready_at"],
        "picked_up_at": data["picked_up_at"],
        "estimated_delivery_at": data["estimated_delivery_at"],
        # Parcels: the rider needs both contacts and what they are carrying (no prices or declared value).
        "parcel": None
        if parcel is None
        else {
            "size": parcel.size.value,
            "category": parcel.category,
            "description": parcel.description,
            "cod_amount_kobo": parcel.cod_amount_kobo,
            **ends,
        },
        "audience": "rider",
    }


def quote_view(quote: Quote) -> dict[str, Any]:
    data = quote.model_dump(mode="json")
    data.pop("settlement", None)
    return data
