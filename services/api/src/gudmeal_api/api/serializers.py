"""Role-aware views of domain objects — each audience sees only what it needs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from ..domain.changes import choices
from ..domain.logistics import WAYBILL_STEPS, stage_label, stage_step
from ..domain.models import DeliveryAssignment, Order, OrderChange, OrderEvent, PricedLine, Quote
from ..domain.order_rules import (
    MOVING,
    UNDERWAY,
    customer_actions,
    may_collect,
    may_hand_back,
    needs_ready,
    open_changes,
    shop_actions,
)
from ..domain.order_state import ActorType, OrderStatus, progress_label
from ..domain.times import is_late, ready_by
from ..domain.wording import (
    called_back,
    cancel_note,
    cancellation,
    change_text,
    event_text,
    for_a_friend,
    is_note,
    progress,
    waiting,
)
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
    step, label = progress(order)
    return {"step": step, "total_steps": 5, "label": label}


def about_a_kilometre(order: Order) -> dict[str, float]:
    """Where a package was collected, without the sender's door."""
    at = order.restaurant_location
    return {"lat": round(at.lat, 2), "lng": round(at.lng, 2)}


def _area_only(place: dict[str, Any]) -> dict[str, Any]:
    """An address without the door: the same fields (the apps read them all), the point to about a kilometre."""
    point = place["location"]
    return {
        **place,
        "line1": place.get("area") or place.get("city") or "",
        "location": {"lat": round(point["lat"], 2), "lng": round(point["lng"], 2)},
        **({"label": ""} if "label" in place else {}),  # a package's is the recipient's name
        **{k: None for k in ("estate", "building", "gate", "instructions", "place_id") if k in place},
    }


#: How the server runs an order: not for the people it is for. The words made from it are (`cancellation`, `waiting`).
INTERNAL = (
    "assignment_id",
    "call_number",
    "cancel_offered_at",
    "cancel_until",
    "cancellation_reason",
    "cancelled_by",
    "change_due_at",
    "dispatch_attempts",
    "dispatch_due_at",
    "near_told_at",
    "not_counted",
    "paid_by_shares",
    "proof_photo",
    "rider_changes",
    "rider_phone",
    "rider_vehicle",
    "search_since",
    "stock_taken",
    "told_delivery_at",
    "travel_minutes",
    "wait_told_at",
)
CALLED_OFF = (OrderStatus.CANCELLED, OrderStatus.REFUND_PENDING, OrderStatus.REFUNDED)
#: A delay that is worth showing next to the time that was promised.
LATE = timedelta(minutes=5)
ALLERGIES = "Allergies:"  # how the apps and Yummy start the note of a line when the customer has any


def _without(*fields: str) -> dict[str, Any]:
    """What `model_dump` leaves out: these fields, how the server runs an order, and which friend of a group a line is for."""
    left_out: dict[str, Any] = dict.fromkeys((*INTERNAL, *fields, "changes"), True)
    return {**left_out, "lines": {"__all__": {"member_uid"}}}


def order_view(order: Order, principal: Principal) -> dict[str, Any]:
    """The order as this person may see it, on the pages that several kinds of people open. The shops' and the team's own
    pages use `shop_view` and `staff_view`: somebody there may have ordered it themselves."""
    if order.customer_id == principal.uid:
        return customer_view(order)
    if principal.can(Permission.ORDERS_READ_ALL):
        return staff_view(order)
    if principal.can_on_restaurant(order.restaurant_id, "orders"):
        return shop_view(order)
    if order.rider_id == principal.uid:
        return rider_view(order)
    raise PermissionError("no view")  # callers must check access first


def customer_view(order: Order) -> dict[str, Any]:
    now = datetime.now(UTC)
    what_the_shop_gets = {"payment": {"split_to_business_kobo"}}
    data = order.model_dump(mode="json", exclude=_without("settlement", "checked_lines") | what_the_shop_gets)
    if order.delivered_at is not None or order.status in CALLED_OFF:
        data["estimated_delivery_at"] = None  # nothing is on its way any more
    return {
        **data,
        "photo_at": _photo_at(order),
        "progress": _progress(order),
        "actions": customer_actions(order, now),
        "cancel_note": cancel_note(order, now),
        "cancellation": cancellation(order, "customer"),
        "rider": rider_of(order),
        "waiting": _dates(waiting(order)),
        "changes": [_change(order, change, "customer") for change in order.changes],
        "late": _is_late(order),
        "audience": "customer",
    }


def _change(order: Order, change: OrderChange, audience: Literal["customer", "shop"]) -> dict[str, Any]:
    """Something that was sold out after the shop took the order. While the customer can choose they see what each answer
    pays back; what is sold out for them, and what they are allergic to, is no secret from the kitchen. In a group order
    it is one from the host, when it is a friend's: the text says that they should ask."""
    data = change.model_dump(
        mode="json", exclude={"asked_by", "line", "member_uid", "refund_parts", "refund_id", "replacement"}
    )
    data |= {
        "replacement": _offered(change.replacement),
        "text": change_text(order, change, audience),
    }
    waiting = change.state == "waiting"
    if audience == "shop":
        return {**data, "line": change.line if waiting else None}
    if for_a_friend(order, change):
        data["allergies"] = []
    return {**data, "choices": choices(order, change) if waiting else []}


def _offered(line: PricedLine | None) -> dict[str, Any] | None:
    if line is None:
        return None
    return line.model_dump(
        mode="json", include={"item_id", "name", "quantity", "selection_labels", "line_total_kobo"}
    )


def rider_of(order: Order) -> dict[str, Any] | None:
    """Who brings it. Their number only while they have the order."""
    if order.rider_id is None:
        return None
    return {
        "name": order.rider_name,
        "phone": (order.call_number or order.rider_phone) if order.status in MOVING else None,
        "vehicle": order.rider_vehicle,
    }


def _is_late(order: Order) -> bool:
    """It is on its way, or being made, and will arrive clearly later than promised."""
    if order.promised_delivery_at is None or order.estimated_delivery_at is None:
        return False
    underway = order.status in UNDERWAY and order.delivered_at is None
    return underway and order.estimated_delivery_at - order.promised_delivery_at >= LATE


def _photo_at(order: Order) -> str | None:
    """When the rider took a photo of the delivery; the photo itself is at GET …/orders/{id}/photo."""
    return order.proof_photo.at.isoformat() if order.proof_photo else None


def _dates(value: dict[str, Any] | None) -> dict[str, Any] | None:
    if value is None:
        return None
    return {k: v.isoformat() if isinstance(v, datetime) else v for k, v in value.items()}


def shop_view(order: Order) -> dict[str, Any]:
    now = datetime.now(UTC)
    data = order.model_dump(mode="json", exclude=_without("settlement", "customer_phone"))
    address = data.get("delivery_address")
    if address:
        data["delivery_address"] = {"area": address.get("area"), "city": address.get("city")}
    due = ready_by(order)
    left = None
    if order.status == OrderStatus.SUBMITTED_TO_RESTAURANT and order.accept_by is not None:
        left = max(0, int((order.accept_by - now).total_seconds()))
    return {
        **data,
        "progress": _progress(order),
        "actions": shop_actions(order),
        "accept_seconds_left": left,  # by the server's clock: a till's own may be wrong
        "ready_by": due.isoformat() if due else None,
        "late": is_late(order, now),
        "allergy_notes": allergy_notes(order),
        "changes": [_change(order, change, "shop") for change in order.changes],
        "cancellation": cancellation(order, "shop"),
        "restaurant_earning_kobo": order.settlement.restaurant_earning_kobo,
        "commission_kobo": order.settlement.commission_kobo,
        "audience": "restaurant",
    }


def allergy_notes(order: Order) -> list[str]:
    """What the kitchen must not miss. The apps write a customer's allergies in front of each line's own note."""
    found = []
    for line in order.lines:
        for part in (line.notes or "").split(" · "):
            if part.strip().startswith(ALLERGIES):
                found.append(part.strip().removeprefix(ALLERGIES).strip())
    return [note for note in dict.fromkeys(found) if note]


def staff_view(order: Order) -> dict[str, Any]:
    due = ready_by(order)
    return {
        **order.model_dump(mode="json", exclude={"proof_photo"}),
        "photo_at": _photo_at(order),
        "progress": _progress(order),
        "cancellation": cancellation(order, "team"),
        "ready_by": due.isoformat() if due else None,
        "late": _is_late(order),
        "allergy_notes": allergy_notes(order),
        "changes": [
            {**change.model_dump(mode="json"), "text": change_text(order, change, "team")}
            for change in order.changes
        ],
        "audience": "staff",
    }


#: Whose own words somebody reads in an order's history. What a customer writes about the shop or the rider goes to our
#: team, who pass on what is needed.
WORDS_OF: dict[str, tuple[ActorType, ...]] = {
    "customer": (ActorType.CUSTOMER, ActorType.RESTAURANT),
    "shop": (ActorType.RESTAURANT,),
    "rider": (),
}


def event_view(
    event: OrderEvent, order: Order, reader: Literal["customer", "shop", "rider"]
) -> dict[str, Any] | None:
    """A line of the history in the customer's words. Who on the team did it, their notes and the internal details stay with
    the team; None for what only they need to see."""
    text = event_text(event, order)
    if text is None:
        return None
    return {
        "id": event.id,
        "order_id": event.order_id,
        "from_status": event.from_status,
        "to_status": event.to_status,
        "actor_type": event.actor_type,
        "reason": event.reason if event.actor_type in WORDS_OF[reader] else None,
        "at": event.at,
        "kind": "note" if is_note(event) else "step",
        "text": text,
    }


def team_event_view(event: OrderEvent, order: Order) -> dict[str, Any]:
    """The same line for the team, with who did it and all its facts. `text` is what the customer reads, None when they
    don't see it."""
    return {
        **event.model_dump(mode="json"),
        "kind": "note" if is_note(event) else "step",
        "text": event_text(event, order),
    }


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
                "reason_code",
                "ended_by",
                "responded_at",
                "accepted_at",
            },
        ),
        "expires_in_seconds": max(0, int((offer.expires_at - now).total_seconds())),
    }


def rider_view(order: Order, *, pickup_code: bool = False, ready_first: bool = True) -> dict[str, Any]:
    """What the rider of an order needs (`pickup_code`: the shop reads them a code before they may take it; `ready_first`:
    it has to say that the order is ready).

    The rider endpoints always answer with this one: a rider may also be the customer, on the shop's staff or on ours, and
    `order_view` would show them the order as that person."""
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
            {
                **address,
                "contact_phone": order.call_number or address.get("contact_phone") or order.customer_phone,
            }
            if on_the_job
            else _area_only(address) | {"contact_phone": None}
        )
    collect_at = {k: data[k] for k in ("restaurant_name", "restaurant_address", "restaurant_location")}
    ends = {} if parcel is None else {end: data["parcel"][end] for end in ("pickup", "dropoff")}
    if order.call_number is not None:
        ends = {end: stop | {"phone": order.call_number} for end, stop in ends.items()}
    if parcel is not None and not on_the_job:
        ends = {end: _area_only(stop) | {"name": "", "phone": ""} for end, stop in ends.items()}
        start = ends["pickup"]  # a package is collected from a person, not from a shop
        collect_at = {
            # A waybill's rider job is named after the waybill, a package after its sender.
            "restaurant_name": order.restaurant_name if order.is_leg else "Package",
            "restaurant_address": start["line1"],
            "restaurant_location": start["location"],
        }
    due = ready_by(order)
    return {
        "id": order.id,
        "short_code": order.short_code,
        "vertical": order.vertical.value,
        "status": order.status.value,
        "progress": data["progress"],
        "photo_at": _photo_at(order),
        "fulfillment": order.fulfillment.value,
        **collect_at,
        "trip_id": order.trip_id,  # orders of one mixed cart collected in one trip (ADR-0031)
        "customer_name": order.customer_name
        if on_the_job
        else (order.customer_name or "").split(" ")[0] or None,
        "delivery_address": address,
        "items": [{"name": ln.name, "quantity": ln.quantity} for ln in order.lines],
        "rider_pay_kobo": order.settlement.rider_pay_kobo,
        # Waybill rider jobs: first mile ends at a hub (staff confirm the hand-over), last mile at the door.
        "leg_kind": order.leg_kind,
        "hub_handover": order.leg_kind == "first_mile" or order.recalled_at is not None,
        "called_back": order.recalled_at is not None,  # stopped: the package goes to the hub
        "called_back_text": called_back(order),
        "ready": order.ready_at is not None or not needs_ready(order),
        "can_collect": may_collect(order, ready_first=ready_first),
        "customer_is_choosing": bool(open_changes(order)),  # something is sold out: it can't be ready yet
        "ready_by": due.isoformat() if due else None,  # when the shop said it would be
        "ready_at": data["ready_at"],
        "arrived_at_shop_at": data["arrived_at_shop_at"],
        "picked_up_at": data["picked_up_at"],
        "arrived_at_door_at": data["arrived_at_door_at"],
        "delivered_at": data["delivered_at"],
        "can_hand_back": may_hand_back(order),
        "pickup_code_required": pickup_code and needs_ready(order) and on_the_job,
        "estimated_delivery_at": data["estimated_delivery_at"],
        "scheduled_for": data[
            "scheduled_for"
        ],  # a package: when to collect it; else when the customer wants it
        # Parcels: the rider needs both contacts and what they are carrying (no prices or declared value).
        "parcel": None
        if parcel is None
        else {
            "size": parcel.size.value,
            "category": parcel.category,
            "description": parcel.description,
            **ends,
        },
        "audience": "rider",
    }


def quote_view(quote: Quote) -> dict[str, Any]:
    data = quote.model_dump(mode="json")
    data.pop("settlement", None)
    return data
