"""What people are told about an order (ADR-0040): the step it is at, what happened to it, why it was called off, and the
notices that reach a phone. One place, so that the app, the websites, the inbox and Yummy say the same thing."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from .changes import SOLD_OUT, choices
from .hours import LAGOS
from .logistics import Hub
from .models import Fulfillment, Order, OrderChange, OrderEvent, PricedLine, Vertical, WaybillDetails
from .money import format_naira
from .order_rules import AT_THE_SHOP, WAITING, customer_may_cancel, free_window, needs_ready, open_changes
from .order_state import ActorType, OrderStatus, progress_label
from .refunds import ALL_BACK, SMALLER_ORDER
from .times import PARCEL_DISPATCH_LEAD

S = OrderStatus
A = ActorType
Words = tuple[str, str]  # title and text of a notice

#: How each service calls the one who has the goods.
SHOP_WORD: dict[Vertical, str] = {
    Vertical.FOOD: "restaurant",
    Vertical.BEAUTY: "shop",
    Vertical.GROCERY: "store",
    Vertical.PHARMACY: "pharmacy",
    Vertical.MARKET: "shopper",
}
CARE_EMAIL = "customercare@yummy247.com"
MONEY_BACK = "You get all your money back."
BANK_TIME = "Your bank can take up to 10 working days to show it."


# ---- times ----------------------------------------------------------------------------------------------------


def clock(at: datetime) -> str:
    """ "2:20 PM", in Nigerian time."""
    local = at.astimezone(LAGOS)
    return f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"


def _day(at: datetime, now: datetime) -> str:
    day, today = at.astimezone(LAGOS).date(), now.astimezone(LAGOS).date()
    if day == today:
        return ""
    if (day - today).days == 1:
        return "tomorrow "
    return f"on {day.day} {day.strftime('%B')} "


def at_time(at: datetime, now: datetime) -> str:
    """ "at 2:20 PM", "tomorrow at 2:20 PM", "on 27 December at 2:20 PM"."""
    return f"{_day(at, now)}at {clock(at)}"


def about(at: datetime, now: datetime) -> str:
    """ "at about 2:20 PM", with the day when it is not today."""
    return f"{_day(at, now)}at about {clock(at)}"


# ---- the step it is at ----------------------------------------------------------------------------------------


def progress(order: Order) -> tuple[int, str]:
    """Step and label of the customer's timeline (waybills have their own, see domain/logistics.py)."""
    step, label = progress_label(order.status, order.vertical.value)
    if order.status == S.PAID and order.release_at is not None:
        return step, "Scheduled"  # a paid shop order that waits for its time
    there = order.status == S.RIDER_ASSIGNED and order.arrived_at_shop_at is not None
    if order.status == S.RIDER_ASSIGNED and needs_ready(order) and order.ready_at is None:
        doing = {Vertical.FOOD: "Preparing your food", Vertical.MARKET: "Buying your items"}.get(
            order.vertical, "Packing your order"
        )
        return 2, f"{doing}, rider {'waiting' if there else 'on the way'}"
    if there:
        return step, "Rider is at the pickup" if order.is_parcel else "Rider is collecting your order"
    if needs_ready(order) and is_waiting_for_rider(order):
        return (3 if order.ready_at is not None else 2), "Finding a rider"
    return step, label


def is_waiting_for_rider(order: Order) -> bool:
    """The customer was told that there is no rider yet, and there still is none."""
    return order.wait_told_at is not None and order.rider_id is None and order.status in WAITING


def waiting(order: Order) -> dict[str, Any] | None:
    if not is_waiting_for_rider(order):
        return None
    text = "We are still looking for a rider."
    if order.cancel_offered_at is not None:
        text += " You can keep waiting, or cancel and get all your money back."
    return {"kind": "rider", "since": order.search_since or order.wait_told_at, "text": text}


# ---- why it was called off ------------------------------------------------------------------------------------

By = Literal["customer", "shop", "rider", "system", "team"]
#: Reasons the server gives itself (`order.cancellation_reason`); everything else there was typed by a person.
OWN_REASONS = frozenset(
    {
        "payment_timeout",
        "restaurant_timeout",
        "group_cancelled",
        "waybill_called_off",
        "dropped_at_hub",
        "no_rider",
        SOLD_OUT,
    }
)
_BY: dict[str, By] = {
    "customer": "customer",
    "restaurant": "shop",
    "rider": "rider",
    "system": "system",
    "staff": "team",
}


def called_off(order: Order) -> bool:
    return order.cancelled_at is not None and order.completed_at is None


def cancelled_by(order: Order) -> By | None:
    """None for an order from before this was kept, unless its reason says it."""
    if order.cancelled_by is not None:
        return _BY[order.cancelled_by]
    if order.cancellation_reason in ("payment_timeout", "restaurant_timeout"):
        return "system"
    return "customer" if order.cancellation_reason in ("Cancelled by customer", "group_cancelled") else None


#: How a reason often starts. Any other word at its start may be a name ("Chapman machine is down") and stays as it is.
_EVERYDAY = frozenset("the a an we our it its there this that these no not out all some they sorry".split())


def _typed(order: Order) -> str | None:
    """The reason a person gave, ready to stand at the end of a sentence."""
    reason = (order.cancellation_reason or "").strip().rstrip(".")
    if not reason or reason in OWN_REASONS:
        return None
    return reason[0].lower() + reason[1:] if reason.split()[0].lower() in _EVERYDAY else reason


def cancellation(order: Order, audience: Literal["customer", "shop", "team"]) -> dict[str, Any] | None:
    """Who called it off and why, in words for the reader. The team's own words are only for the team."""
    if not called_off(order):
        return None
    by, reason, why = cancelled_by(order), order.cancellation_reason, _typed(order)
    shop = order.restaurant_name
    if reason == SOLD_OUT:
        thing = next((c.name for c in order.changes if c.state == "order_cancelled"), "something")
        who = "You" if audience == "customer" else "The customer"
        return {"by": by, "text": f"{who} cancelled this order because {thing} was sold out."}
    if audience == "team":
        text = {
            "customer": "The customer cancelled it",
            "shop": f"{shop} could not fulfil it",
            "rider": "The rider could not bring it",
            "system": {
                "payment_timeout": "It was not paid in time",
                "restaurant_timeout": f"{shop} did not answer in time",
                "waybill_called_off": "Its waybill was stopped or called off",
            }.get(reason or "", "It was cancelled automatically"),
            "team": "The team cancelled it",
        }.get(by or "", "It was cancelled")
        return {"by": by, "text": f"{text}: {why}." if why else f"{text}."}
    if audience == "shop":
        unanswered = next(
            (c for c in order.changes if c.state == "order_cancelled" and c.answered_by == "nobody"), None
        )
        if unanswered is not None:
            text = f"The customer did not answer about {gone(unanswered)}, and nothing else was in the order."
            return {"by": by, "text": text}
        text = {
            "customer": "The customer cancelled this order.",
            "shop": f"You could not fulfil this order: {why}." if why else "You could not fulfil this order.",
            "system": "It was not accepted in time, so the customer gets a refund."
            if reason == "restaurant_timeout"
            else "This order was cancelled.",
            "team": "Our team cancelled this order.",
        }.get(by or "", "This order was cancelled.")
        return {"by": by, "text": text}
    thing = "booking" if order.is_parcel or order.is_waybill else "order"
    if by == "customer":
        text = (
            "The group order was cancelled."
            if reason == "group_cancelled"
            else f"You cancelled this {thing}."
        )
    elif by == "shop":
        could_not = "could not finish your order" if order.accepted_at else "could not take your order"
        text = f"{shop} {could_not}: {why}." if why else f"{shop} {could_not}."
    elif by == "system" and reason == "restaurant_timeout":
        text = f"{shop} did not answer in time."
    elif by == "system" and reason == "payment_timeout":
        text = f"This {thing} was not paid in time."
    elif by == "team":
        text = f"Our team cancelled this {thing}."
    else:
        text = f"This {thing} was cancelled."
    return {"by": by, "text": text}


def group_called_off(order: Order) -> str:
    """Why a group's order is off, as all its members read it."""
    if cancelled_by(order) == "customer":
        return "Cancelled by the host"
    why = cancellation(order, "customer")
    return why["text"].rstrip(".") if why else "The order was cancelled"


# ---- what happened: the history of an order -------------------------------------------------------------------


def _name(event: OrderEvent, order: Order) -> str:
    return event.metadata.get("rider_name") or order.rider_name or "Your rider"


def is_note(event: OrderEvent) -> bool:
    """Something that happened without a new status: the rider arrived, the shop needs longer."""
    return event.from_status == event.to_status and "note" in event.metadata


def _note_text(event: OrderEvent, order: Order) -> str | None:
    data, shop = event.metadata, order.restaurant_name
    note = data["note"]
    if note == "arrived_at_shop":
        return f"{_name(event, order)} arrived at {'the pickup' if order.is_parcel else shop}"
    if note == "arrived_at_door":
        return f"{_name(event, order)} is outside"
    if note == "more_time":
        return f"{shop} needs {data.get('minutes')} more minutes"
    if note == "late_told":
        at = data.get("arrives_at")
        return f"It takes longer. New time: about {clock(datetime.fromisoformat(at))}" if at else None
    if note in ("sold_out", "sold_out_removed", "sold_out_replaced", "sold_out_found"):
        change = next((c for c in order.changes if c.id == data.get("change_id")), None)
        return _change_text(note, data, shop, theirs=change is not None and paid_by_a_friend(order, change))
    return {
        "looking_for_rider_told": "We are still looking for a rider",
        "cancel_offered": "No rider yet. You may cancel and get all your money back",
        "ready": "Your order is ready",
        "instructions_changed": "The delivery instructions were changed",
        "problem_reported": "The rider reported a problem. Our team is looking into it",
        "called_back": "The waybill was stopped. The rider brings the package to the hub",
    }.get(note)


def _change_text(note: str, data: dict[str, Any], shop: str, *, theirs: bool = False) -> str:
    gone, instead = data.get("gone"), data.get("instead")
    if note == "sold_out":
        return f"{gone} is sold out" + (f". {shop} offers {instead} instead" if instead else "")
    if note == "sold_out_replaced":
        return f"{instead} instead of {gone}"
    if note == "sold_out_found":
        return f"{shop} has {gone} after all"
    money = format_naira(int(data.get("refund_kobo") or 0))
    return f"{gone} was sold out and is off the order. {money} goes back to {'whoever paid for it' if theirs else 'you'}"


def event_text(event: OrderEvent, order: Order) -> str | None:
    """One line of the history in the customer's words; None for what only the team needs to see."""
    if is_note(event):
        return _note_text(event, order)
    if event.metadata.get("refund_refused"):  # the order goes back to how it was
        return "This refund was not approved"
    shop, rider, to = order.restaurant_name, _name(event, order), event.to_status
    parcel = order.is_parcel or order.is_waybill
    if to in (S.PREPARING, S.READY_FOR_PICKUP) and event.from_status == S.RIDER_ASSIGNED:
        return f"{rider} could not continue. We looked for another rider"
    if to == S.REFUND_PENDING:
        why = cancellation(order, "customer") if order.cancelled_at == event.at else None
        started = "We are checking a refund" if event.metadata.get("refund_auto_approve") is False else None
        return " ".join(x for x in (why and why["text"], started or "Refund started") if x)
    if to == S.CANCELLED:
        why = cancellation(order, "customer")
        return why["text"].rstrip(".") if why else "Cancelled"
    if to == S.DISPUTED:
        return (
            "You told us that it did not arrive"
            if event.actor_type == A.CUSTOMER
            else "Our team is looking into it"
        )
    ready = "Looking for a rider" if parcel else "Your order is ready"
    return {
        S.DRAFT: "You booked it" if parcel else "You placed the order",
        S.PENDING_PAYMENT: "Waiting for your payment",
        S.PAID: "Payment received",
        S.SUBMITTED_TO_RESTAURANT: f"Sent to {shop}",
        S.RESTAURANT_ACCEPTED: f"{shop} accepted your order",
        S.PREPARING: f"{shop} started on your order",
        S.READY_FOR_PICKUP: ready,
        S.RIDER_ASSIGNED: f"{rider} is your rider",
        S.PICKED_UP: f"{rider} collected your {'package' if parcel else 'order'}",
        S.IN_TRANSIT: "On the way",
        S.DELIVERED: "Delivered",
        S.COMPLETED: "Completed",
        S.PARTIALLY_REFUNDED: "Part of your money was refunded",
        S.REFUNDED: "Your money was refunded",
    }.get(to)


# ---- notices to the customer ----------------------------------------------------------------------------------

# Per-service wording; falls back to CUSTOMER_NOTIFY.
NOTIFY_BY_VERTICAL: dict[Vertical, dict[OrderStatus, Words]] = {
    Vertical.BEAUTY: {
        S.RESTAURANT_ACCEPTED: ("Order accepted", "{restaurant} is packing your order"),
        S.DELIVERED: ("Delivered", "Your order from {restaurant} has arrived"),
    },
    Vertical.GROCERY: {
        S.RESTAURANT_ACCEPTED: ("Order accepted", "{restaurant} is packing your order"),
        S.DELIVERED: ("Delivered", "Your order from {restaurant} has arrived"),
    },
    Vertical.PHARMACY: {
        S.RESTAURANT_ACCEPTED: ("Order accepted", "{restaurant} is packing your order"),
        S.DELIVERED: ("Delivered", "Your order from {restaurant} has arrived"),
    },
    Vertical.MARKET: {
        S.RESTAURANT_ACCEPTED: ("Shopper on it", "{restaurant} is buying your items"),
        S.DELIVERED: ("Delivered", "Your foodstuff has arrived"),
    },
    Vertical.WAYBILL: {
        S.DELIVERED: ("Delivered", "Your interstate package has been delivered"),
        S.DISPUTED: ("Under review", "Our team is looking into your waybill"),
        S.REFUND_PENDING: ("Refund started", "We're refunding your waybill booking"),
        S.CANCELLED: ("Booking cancelled", "Your waybill booking was cancelled"),
    },
    Vertical.PARCEL: {
        S.READY_FOR_PICKUP: (
            "Finding a rider",
            "We have your payment and are finding a rider to collect your package",
        ),
        S.RIDER_ASSIGNED: ("Rider assigned", "{rider} is heading to collect your package"),
        S.PICKED_UP: ("Package picked up", "{rider} has your package and is on the way"),
        S.DELIVERED: ("Delivered", "Your package has been delivered"),
        S.DISPUTED: ("Under review", "Our team is looking into your package delivery"),
        S.REFUND_PENDING: ("Refund started", "We're refunding your package booking"),
        S.CANCELLED: ("Booking cancelled", "Your package booking was cancelled"),
    },
}

CUSTOMER_NOTIFY: dict[OrderStatus, Words] = {
    S.SUBMITTED_TO_RESTAURANT: ("Payment received", "We sent your order to {restaurant}"),
    S.RESTAURANT_ACCEPTED: ("Order accepted", "{restaurant} is preparing your order"),
    S.READY_FOR_PICKUP: ("Ready", "Your order from {restaurant} is ready"),
    S.RIDER_ASSIGNED: ("Rider assigned", "{rider} is heading to {restaurant}"),
    S.PICKED_UP: ("On the way", "{rider} has picked up your order"),
    S.DELIVERED: ("Delivered", "Enjoy your meal from {restaurant}!"),
    S.REFUND_PENDING: ("Refund started", "We're refunding your order from {restaurant}"),
    S.DISPUTED: ("Under review", "Our team is looking into your order from {restaurant}"),
    S.CANCELLED: ("Order cancelled", "Your order from {restaurant} was cancelled"),
}


#: News that also says when it arrives (services/arrivals.py works it out before they are told).
SAYS_WHEN = frozenset({S.RESTAURANT_ACCEPTED, S.RIDER_ASSIGNED, S.PICKED_UP})


def news_for_customer(order: Order, event: OrderEvent, now: datetime | None = None) -> Words | None:
    """Title and text of what the customer hears about this step, if anything."""
    now = now or event.at
    booking = {Vertical.PARCEL: "package booking", Vertical.WAYBILL: "waybill booking"}.get(order.vertical)
    status, shop = order.status, order.restaurant_name
    if status == S.CANCELLED and order.cancellation_reason == "payment_timeout":
        # They may have paid for another order from the same shop meanwhile: say which one it is.
        if booking:
            return (
                "Not paid in time",
                f"Your {booking} {order.short_code} was not paid in time and is cancelled",
            )
        return (
            "Not paid in time",
            f"Order {order.short_code} was not paid in time, so it was not sent to {shop}",
        )
    if status == S.CANCELLED and cancelled_by(order) == "customer":
        # Never paid, and their own doing. After a change the checkout does it too, while they order the same things again.
        return None
    if status == S.PAID and order.release_at is not None and order.release_at > now:
        return "Payment received", f"We send your order to {shop} {at_time(order.release_at, now)}"
    if status == S.PAID and order.is_parcel and order.scheduled_for is not None:
        if order.scheduled_for - PARCEL_DISPATCH_LEAD <= now:
            return None  # the search for a rider starts at once, and says that we have the payment
        return "Payment received", f"A rider collects your package {at_time(order.scheduled_for, now)}"
    if status == S.SUBMITTED_TO_RESTAURANT and order.paid_by_shares:
        return None  # all who paid a part of it hear that together (services/group_orders.py)
    if status == S.REFUND_PENDING:
        # Somebody of the team asked for it, and finance may still say no: no promise yet.
        checking = event.metadata.get("refund_auto_approve") is False
        if order.cancelled_at == event.at and cancelled_by(order) in ("shop", "system", "team"):
            why = cancellation(order, "customer")
            assert why is not None
            money = (
                "We are checking your refund and tell you as soon as it is decided."
                if checking
                else MONEY_BACK
            )
            return ("Booking cancelled" if booking else "Order cancelled"), f"{why['text']} {money}"
        if checking:
            return "Refund requested", f"We are checking a refund for your {booking or f'order from {shop}'}"
    if status in (S.PREPARING, S.READY_FOR_PICKUP) and event.from_status == S.RIDER_ASSIGNED:
        return finding_another_rider(order)
    template = NOTIFY_BY_VERTICAL.get(order.vertical, {}).get(status) or CUSTOMER_NOTIFY.get(status)
    if template is None:
        return None
    title, body = template
    if status == S.READY_FOR_PICKUP and not booking:
        body = (
            "Your order from {restaurant} is ready to collect"
            if order.fulfillment == Fulfillment.PICKUP
            else "Your order from {restaurant} is ready for the rider"
        )
    if status == S.RIDER_ASSIGNED and event.metadata.get("changed_rider"):
        title = "New rider"
    text = body.format(restaurant=shop, rider=order.rider_name or "Your rider")
    at = order.estimated_delivery_at
    if status in SAYS_WHEN and at is not None and at > now and order.vertical != Vertical.WAYBILL:
        it = "It" if status != S.RIDER_ASSIGNED else "Your package" if booking else "Your order"
        verb = "be ready" if order.fulfillment == Fulfillment.PICKUP else "arrive"
        text += f". {it} should {verb} {about(at, now)}"
    return title, text


def finding_another_rider(order: Order) -> Words:
    what = "package" if order.is_parcel or order.is_waybill else f"order from {order.restaurant_name}"
    return (
        "Finding another rider",
        f"Your rider could not continue. We are finding another one for your {what}",
    )


def takes_longer(order: Order, at: datetime, now: datetime) -> Words:
    if order.fulfillment == Fulfillment.PICKUP:
        return (
            "It takes longer",
            f"{order.restaurant_name} needs more time. Your order should be ready {about(at, now)}",
        )
    what = "package" if order.is_parcel or order.is_waybill else f"order from {order.restaurant_name}"
    return "It takes longer", f"Sorry, your {what} is late. It should now arrive {about(at, now)}"


def still_looking(order: Order) -> Words:
    what = "package" if order.is_parcel or order.is_waybill else f"order from {order.restaurant_name}"
    return (
        "Still looking for a rider",
        f"No rider has taken your {what} yet. We keep looking and will tell you",
    )


def you_may_cancel(order: Order) -> Words:
    what = "package" if order.is_parcel or order.is_waybill else f"order from {order.restaurant_name}"
    return (
        "Still no rider",
        f"We could not find a rider for your {what} yet. You can keep waiting, or cancel and get all your money back",
    )


def not_collected(order: Order) -> Words:
    return (
        "Your order is waiting for you",
        f"{order.restaurant_name} has your order {order.short_code} ready. Can't you collect it? Write to us in the app",
    )


def still_at_hub(w: WaybillDetails) -> Words:
    return (
        "Your package is waiting",
        f"{w.recipient.name} has not collected waybill {w.tracking_code} at {w.destination_hub_name} yet. Remind them, or "
        "write to us in the app",
    )


def bring_to_hub(w: WaybillDetails, hub: Hub, *, back: bool) -> Words:
    """To the rider who has the package of a waybill that was stopped or called off."""
    do = "Please don't deliver it: bring it back" if back else "Please bring it"
    return (
        "Bring the package to the hub",
        f"Waybill {w.tracking_code} was stopped. {do} to {hub.name}, {hub.address}. The team there takes it in, and you "
        "are paid for the trip",
    )


def called_back(order: Order) -> str | None:
    """The same on the rider's job, for as long as they have the package."""
    if order.recalled_at is None or order.parcel is None or order.status not in (S.PICKED_UP, S.IN_TRANSIT):
        return None
    hub = order.parcel.dropoff
    do = "Please bring it" if order.leg_kind == "first_mile" else "Please don't deliver it: bring it back"
    return (
        f"This delivery was stopped. {do} to {hub.name}, {hub.line1}. The team there takes it in, and you are paid for "
        "the trip."
    )


def package_at_hub(order: Order, w: WaybillDetails, hub: Hub) -> Words:
    """To the sender, when a rider brought it there because the waybill was stopped or called off."""
    if order.status == S.DISPUTED:
        now = f"{hub.name} keeps your package while our team looks into waybill {w.tracking_code}"
    elif hub.id == w.origin_hub_id:
        now = (
            f"Your booking was called off. Collect your package at {hub.name}, {hub.address} ({hub.hours}) with tracking "
            f"number {w.tracking_code}"
        )
    else:
        now = f"{hub.name} keeps your package. Write to us in the app about how you get it back"
    return "Your package is at the hub", now


def almost_there(order: Order) -> Words:
    rider = order.rider_name or "Your rider"
    what = "package" if order.is_parcel or order.is_waybill else "order"
    return "Almost there", f"{rider} is close with your {what}. Have your delivery code ready"


def rider_outside(order: Order) -> Words:
    rider = order.rider_name or "Your rider"
    return (
        "Your rider is outside",
        f"{rider} is outside. Give them your delivery code when you have your order",
    )


def rider_at_sender(order: Order) -> Words:
    rider = order.rider_name or "Your rider"
    return "Your rider is here", f"{rider} is here to collect your package"


# ---- something is sold out (domain/changes.py) ----------------------------------------------------------------


def some(quantity: int, name: str) -> str:
    """ "Chapman", "2 × Chapman"."""
    return name if quantity == 1 else f"{quantity} × {name}"


def gone(change: OrderChange) -> str:
    return some(change.quantity, change.name)


def missing(order: Order, change: OrderChange) -> str:
    """The same, or "1 of 2 × Chapman" while the order has more of them: nobody should leave out what is still there."""
    if change.state == "waiting" and change.line < len(order.lines):
        rest = order.lines[change.line].quantity - change.quantity
    else:
        same = (change.item_id, change.options, change.member_uid)
        rest = sum(o.quantity for o in order.lines if (o.item_id, o.selection_labels, o.member_uid) == same)
    return f"{change.quantity} of {change.quantity + rest} × {change.name}" if rest > 0 else gone(change)


def for_a_friend(order: Order, change: OrderChange) -> bool:
    """In a group order: it is not the host's own, though the host decides."""
    return change.member_uid not in (None, order.customer_id)


def paid_by_a_friend(order: Order, change: OrderChange) -> bool:
    """In a group where everybody pays their own share it is a friend's: the money goes back to whoever paid for it."""
    return order.paid_by_shares and for_a_friend(order, change)


def _instead(offer: PricedLine) -> str:
    return some(offer.quantity, offer.name)


def change_text(order: Order, change: OrderChange, audience: Literal["customer", "shop", "team"]) -> str:
    """What became of it so far, for the page of the order."""
    shop, thing, offer = order.restaurant_name, missing(order, change), change.replacement
    ours = audience == "customer"
    whom = "whoever paid for it" if paid_by_a_friend(order, change) else "you"
    back = f" {format_naira(change.refund_kobo)} goes back to {whom}." if ours and change.refund_kobo else ""
    match change.state:
        case "waiting" if ours:
            offers = f" They offer {_instead(offer)} instead." if offer else ""
            if offer and change.allergies and for_a_friend(order, change):
                offers += " It may not suit the friend it is for: ask them before you choose."
            return f"{thing} is sold out at {shop}.{offers}"
        case "waiting":
            until = f" until {clock(change.answer_by)}" if change.answer_by else ""
            return f"The customer can choose{until} what to do about {thing}."
        case "accepted":
            assert offer is not None
            chosen = "You chose" if ours else "The customer chose"
            return f"{chosen} {_instead(offer)} instead of {thing}.{back}"
        case "removed":
            why = {
                "nobody": " We had no answer in time." if ours else " The customer did not answer in time.",
                "rule": " You asked us to leave out what is sold out."
                if ours
                else " The customer asked us to leave out what is sold out.",
            }.get(change.answered_by or "", "")
            return f"{thing} was sold out and is off {'your' if ours else 'the'} order.{why}{back}"
        case "order_cancelled":
            return f"{gone(change)} was sold out, and the order was cancelled."
    if change.answered_by == "shop":
        if audience != "shop":
            return f"{shop} has {gone(change)} after all."
        return f"You have {gone(change)} after all.{' It is back on your menu.' if change.taken_off else ''}"
    return f"{gone(change)} was sold out."


def please_choose(order: Order, change: OrderChange) -> Words:
    """The question, and what happens without an answer."""
    assert change.answer_by is not None
    until, offer = clock(change.answer_by), change.replacement
    offers = f"{order.restaurant_name} offers {_instead(offer)} instead. " if offer else ""
    without = next((c for c in choices(order, change) if c["answer"] == "remove"), None)
    if without is None:
        whose = "everybody gets their" if order.paid_by_shares else "you get all your"
        then = f"we cancel your order, and {whose} money back"
    elif paid_by_a_friend(order, change):
        money = format_naira(without["refund_kobo"])
        then = f"we take it off the order, and whoever paid for it gets {money} back"
    else:
        then = f"we take it off your order and pay you back {format_naira(without['refund_kobo'])}"
    return (
        f"{change.name} is sold out",
        f"{offers}Please choose what we do by {until}. If we don't hear from you, {then}",
    )


def check_the_offer(order: Order, change: OrderChange) -> Words:
    """To the friend of a group whose food it is, when what is offered may contain what they can't eat."""
    host = (order.customer_name or "").split(" ")[0] or "the host"
    return (
        f"{change.name} is sold out",
        f"{order.restaurant_name} offers {_instead(change.replacement)} for you instead. It may contain "
        f"{' and '.join(change.allergies)}. Tell {host} if you don't want it: they choose for the group",
    )


def change_news(order: Order, change: OrderChange) -> Words | None:
    """What the customer hears about it when they did not decide it themselves just now."""
    if change.state == "removed":
        return f"{change.name} is off your order", change_text(order, change, "customer")
    if change.state == "withdrawn" and change.answered_by == "shop":
        return (
            f"{change.name} is there after all",
            f"{order.restaurant_name} found it: your order stays as it was",
        )
    return None


def change_news_for_shop(order: Order, change: OrderChange) -> Words | None:
    """The kitchen waits for this answer. That the customer cancelled the order it hears as always."""
    if change.state == "accepted" and change.replacement is not None:
        return (
            f"Order {order.short_code}: {_instead(change.replacement)}",
            f"The customer agreed to {_instead(change.replacement)} instead of {missing(order, change)}.",
        )
    if change.state == "removed":
        why = "did not answer in time" if change.answered_by == "nobody" else "does not want anything instead"
        out = missing(order, change)
        return f"Order {order.short_code}: leave out {out}", f"The customer {why}. The rest stays."
    if change.state == "order_cancelled" and change.answered_by == "nobody":
        return (
            f"Order {order.short_code} was cancelled",
            f"The customer did not answer about {gone(change)}, and nothing else was in the order. "
            "Please stop working on it.",
        )
    return None


# ---- notices to the shop --------------------------------------------------------------------------------------


def rider_at_shop(order: Order) -> Words:
    rider = order.rider_name or "The rider"
    return "The rider is here", f"{rider} is here for order {order.short_code}"


def news_for_shop(order: Order, previous: OrderStatus) -> Words | None:
    """The shop had this order, and somebody else called it off."""
    if previous not in {S.SUBMITTED_TO_RESTAURANT, *AT_THE_SHOP} or not needs_ready(order):
        return None
    why = cancellation(order, "shop")
    if why is None or why["by"] == "shop":
        return None
    stop = "" if previous == S.SUBMITTED_TO_RESTAURANT else " Please stop working on it."
    return f"Order {order.short_code} was cancelled", f"{why['text']}{stop}"


def paid_all_the_same(order: Order, kobo: int, reader: Literal["shop", "rider"]) -> Words:
    """An order came to nothing, and they are paid for what they had done for it (it is on the books by now)."""
    money = format_naira(kobo)
    if reader == "shop":
        how = (
            f"{money} for it is yours: Paystack sent it to your bank account when the customer paid."
            if order.payment.split_to_business_kobo
            else f"{money} for it comes with your weekly payout."
        )
        return (
            f"Order {order.short_code}: you are paid for it",
            f"It was called off after you had prepared it. {how}",
        )
    return (
        f"You are paid for order {order.short_code}",
        f"It was called off after you had come for it. {money} is in your earnings.",
    )


# ---- notes under the cancel button ----------------------------------------------------------------------------


def cancel_note(order: Order, now: datetime) -> str | None:
    """Until when cancelling is free, or why it is not possible any more (domain/order_rules.py decides)."""
    if order.is_leg:
        return None
    if order.waybill is not None:
        if order.status != S.PAID or not customer_may_cancel(order, now):
            return None
        fetched = order.waybill.first_mile == "pickup"
        return f"Free until {'a rider takes your package' if fetched else 'you hand your package in at the hub'}."
    word = SHOP_WORD.get(order.vertical, "shop")
    if order.is_parcel:
        return (
            "Free until a rider takes your package." if order.status in (S.PAID, S.READY_FOR_PICKUP) else None
        )
    if order.status in (S.PAID, S.SUBMITTED_TO_RESTAURANT):
        return f"Free until the {word} accepts."
    if order.status in (S.PICKED_UP, S.IN_TRANSIT):
        return "Your rider already has it. Write to us if something is wrong."
    if order.status not in AT_THE_SHOP:
        return None
    if order.cancel_offered_at is not None and order.rider_id is None:
        return MONEY_BACK
    if asked := open_changes(order):
        return f"You can still cancel it when you answer about {asked[0].name}."
    if order.cancel_until is not None and free_window(order, now):
        return f"Free until {clock(order.cancel_until)}."
    return f"The {word} has started on it. Write to us if something is wrong."


# ---- refunds --------------------------------------------------------------------------------------------------

RefundStep = Literal["reviewing", "on_the_way", "needs_details", "paid_back", "declined"]
#: What a customer sees of the state of a refund.
REFUND_STEP: dict[str, RefundStep] = {
    "requested": "reviewing",
    "approved": "on_the_way",
    "processing": "on_the_way",
    "failed": "on_the_way",
    "needs_attention": "needs_details",
    "succeeded": "paid_back",
    "called_off": "paid_back",
    "rejected": "declined",
}


def account_news(now: str, was: str, *, shop: str | None = None) -> Words | None:
    """What a shop, or a rider, hears when our team suspends them, and when that is over. (Why is on our team's records: they
    ask us, and somebody answers.)"""
    if now == was:
        return None
    if now == "suspended":
        ask = "To know why, or if you think this is a mistake, write to our team under Help."
        if shop:
            return (
                f"{shop} is suspended",
                f"Customers can't order from it for now. The orders you have already go on. {ask}",
            )
        return "Your rider account is suspended", f"You can't take deliveries for now. {ask}"
    if was != "suspended":
        return None
    if shop:
        if now != "active":
            return None
        return (
            f"{shop} can take orders again",
            "The suspension is over. Customers can order while it is open.",
        )
    if now == "active":
        return "You can take deliveries again", "The suspension is over. Go online when you are ready."
    return "Your suspension is over", "You can go online once our team has checked your ID card."


def back_to(channel: str | None, sent_to: str | None = None) -> str:
    """Where a refund goes: "the card you paid with", "GTBank ••••6789"."""
    if sent_to:
        return f"your account at {sent_to}"
    if channel == "card":
        return "the card you paid with"
    if channel in ("bank", "bank_transfer", "ussd", "eft", "dedicated_nuban"):
        return "the bank account you paid from"
    return "where you paid from"


def on_day(at: datetime) -> str:
    """ "on 25 December", in Nigerian time."""
    day = at.astimezone(LAGOS)
    return f"on {day.day} {day.strftime('%B')}"


def refund_text(
    status: str,
    destination: str,
    *,
    sent_at: datetime | None,
    paid_at: datetime | None,
    reason_code: str | None = None,
) -> str:
    """What comes next, for the customer who waits for this refund."""
    match status:
        case "requested" if (
            reason_code in ALL_BACK
        ):  # nobody asks whether they get it, only whether the sum is right
            return (
                "We check the amount before the money goes back to you, and tell you when it is on its way."
            )
        case "requested":
            return "We are checking this refund, and tell you as soon as it is decided."
        case "failed":
            return "The bank has not taken it yet. Our team is sorting it out: you don't have to do anything."
        case "needs_attention":
            return "The bank could not tell which account you paid from. Add your bank account, and we send it there."
        case "succeeded":
            when = f" {on_day(paid_at)}" if paid_at else ""
            return f"Paid back{when} to {destination}. {BANK_TIME}"
        case "called_off":
            return "This money went back to you another way already, so we did not send it a second time."
        case "rejected":
            return "We looked into it and could not approve this refund. Message us from Help if you have questions."
    when = f"Sent {on_day(sent_at)}. It goes back" if sent_at else "It goes back"
    return f"{when} to {destination}. {BANK_TIME}"


def refund_news(
    step: str,
    reason_code: str | None,
    money: str,
    what: str,
    destination: str,
    *,
    page: bool = True,
    shared: bool = False,
    pay_again: bool = True,
) -> Words | None:
    """The notice about a refund. `step`: approved, needs_details, failed, succeeded or rejected; `what`: "order AB12CD from
    Mama Put"; `page`: there is an order with a page of its own; `shared`: friends split the bill; `pay_again`: it can still
    be paid. It is only called paid when the payment provider said so."""
    if step == "rejected":
        return (
            "Refund not approved",
            f"We looked into it and could not approve your refund of {money} for {what}. Message us from Help if you have "
            "questions.",
        )
    if step == "approved":
        if reason_code == "duplicate_payment" and shared:  # by one friend twice, or by two for the same share
            return (
                "This was paid already",
                f"We got more money for {what} than there was to pay. {money} goes back to {destination}. {BANK_TIME}",
            )
        if reason_code == "duplicate_payment":
            return (
                "You paid twice",
                f"We got a second payment for {what}. {money} goes back to {destination}. {BANK_TIME}",
            )
        if reason_code == "late_payment":
            return (
                "Your payment goes back",
                f"{money} arrived after {what} was cancelled. It goes back to {destination}. {BANK_TIME}",
            )
        if reason_code == "payment_mismatch":
            return (
                "Your payment goes back",
                f"{money} arrived for {what}, which is not what was to be paid. It goes back to {destination}"
                f"{', and you can pay again' if pay_again else ''}. {BANK_TIME}",
            )
        return "Refund approved", f"{money} for {what} is on its way to {destination}. {BANK_TIME}"
    if step == "needs_details":
        how = "Add your bank account on the order's page" if page else "Tell us your bank account under Help"
        return (
            "Where should your refund go?",
            f"The bank could not tell which account you paid from. {how}, and we send your {money} there.",
        )
    if step == "failed":
        return (
            "Your refund takes longer",
            f"The bank has not taken your refund of {money} for {what} yet. Our team is sorting it out: you don't have to "
            "do anything.",
        )
    if step == "succeeded" and reason_code == SMALLER_ORDER:
        return (
            "Refund paid",
            f"{money} for what was sold out in {what} went back to {destination}. {BANK_TIME}",
        )
    if step == "succeeded" and reason_code != "chargeback":
        return "Refund paid", f"{money} for {what} went back to {destination}. {BANK_TIME}"
    return None
