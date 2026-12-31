"""What people ask our team (ADR-0042): what a request is about, how soon it should be answered and solved, what the
person who asked can do with it, and who sees what of it."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta
from statistics import median
from typing import Any

from .models import REQUESTS, Order, SupportTicket, TicketCategory, TicketMessage
from .operations import PRIORITIES, Priority, SupportTargets

#: Requests the team still has to do something about: the Support page opens on these.
ACTIVE = ("open", "escalated", "in_progress")
ENDED = ("resolved", "closed")
PHOTOS_PER_TICKET = 4
TIMES_REOPENED = 3
#: People wait for these with an order, or their money, in the air.
PRESSING: frozenset[str] = frozenset({"rider", "payment", "not_received"})
#: About what the shop did: it reads these complaints and can say what happened.
ABOUT_THE_SHOP: frozenset[str] = frozenset(
    {"missing_item", "wrong_order", "quality", "damaged", "substitution", "shop"}
)
#: About single things of an order: the form asks which ones.
ABOUT_ITEMS: frozenset[str] = frozenset({"missing_item", "wrong_order", "quality", "damaged", "substitution"})

IN_WORDS: dict[TicketCategory, str] = {
    "missing_item": "Something is missing",
    "wrong_order": "The wrong thing came",
    "damaged": "It came damaged or spilled",
    "quality": "Not good, or not fresh",
    "substitution": "Something was replaced without asking me",
    "late_delivery": "It came late",
    "not_received": "It never came",
    "payment": "Payment or refund",
    "rider": "The rider",
    "shop": "The shop",
    "account": "My account",
    "ai_answer": "An answer from Yummy",
    "operations": "An alert",
    "other": "Something else",
}
#: The same for the people who work with us.
AT_WORK: dict[str, str] = {"payment": "Pay and payouts", "rider": "A rider", "shop": "A shop"}
STATUS_IN_WORDS: dict[str, str] = {
    "open": "Waiting for our team",
    "in_progress": "Our team is on it",
    "escalated": "Passed on to a senior member of our team",
    "resolved": "Solved",
    "closed": "Closed",
}
#: How the texts of a rider's emergency and of a request to close an account start: for our team, nobody typed them.
EMERGENCY = "[EMERGENCY] "
CLOSE_ACCOUNT = "[CLOSE ACCOUNT]"
_NUMBERS = re.compile(r"\+?\d[\d\s().-]{6,}\d")
_EMAILS = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")


def label(ticket: SupportTicket) -> str:
    at_work = ticket.opened_by_role in ("rider", "shop")
    return (AT_WORK.get(ticket.category) if at_work else None) or IN_WORDS[ticket.category]


def priority_of(category: str) -> Priority:
    return "high" if category in PRESSING else "normal"


def more_urgent(priority: Priority) -> Priority:
    return PRIORITIES[min(PRIORITIES.index(priority) + 1, len(PRIORITIES) - 1)]


def is_complaint(ticket: SupportTicket) -> bool:
    """A customer's request about what the shop did with an order."""
    return ticket.category in ABOUT_THE_SHOP and ticket.opened_by_role == "customer" and bool(ticket.order_id)


def about_the_rider(ticket: SupportTicket) -> bool:
    """A customer's complaint about whoever brought the order."""
    return ticket.category == "rider" and ticket.opened_by_role == "customer" and bool(ticket.order_id)


def reference_of(ticket: SupportTicket) -> str:
    """Tickets from before they had one of their own get it from their id."""
    return ticket.reference or f"HELP-{ticket.id[:6].upper()}"


# ---- in time? -------------------------------------------------------------------------------------------------


def is_active(ticket: SupportTicket) -> bool:
    return ticket.status in ACTIVE


def waiting_since(ticket: SupportTicket) -> datetime | None:
    """Since when they wait for our answer."""
    if not is_active(ticket):
        return None
    if ticket.waits_since is not None:
        return ticket.waits_since
    return None if ticket.first_answer_at or ticket.resolution else ticket.created_at


def answer_due(ticket: SupportTicket, targets: SupportTargets) -> datetime | None:
    since = waiting_since(ticket)
    return since + timedelta(minutes=targets.first_answer_minutes[ticket.priority]) if since else None


def solve_due(ticket: SupportTicket, targets: SupportTargets) -> datetime | None:
    if not is_active(ticket):
        return None
    return (ticket.reopened_at or ticket.created_at) + timedelta(hours=targets.solve_hours[ticket.priority])


def is_overdue(ticket: SupportTicket, targets: SupportTargets, now: datetime) -> bool:
    return any(
        due is not None and due < now for due in (answer_due(ticket, targets), solve_due(ticket, targets))
    )


def in_time(ticket: SupportTicket, targets: SupportTargets, now: datetime) -> bool | None:
    """Was the first answer given in time? None while it can still be."""
    due = ticket.created_at + timedelta(minutes=targets.first_answer_minutes[ticket.priority])
    if ticket.first_answer_at is not None:
        return ticket.first_answer_at <= due
    if ticket.resolution or ticket.status in ENDED:
        return None  # from before it was kept, or closed without words
    return False if now > due else None


def _span(minutes: int) -> str:
    if minutes % 1440 == 0 and minutes > 1440:
        return f"{minutes // 1440} days"
    if minutes % 60 == 0:
        return "an hour" if minutes == 60 else f"{minutes // 60} hours"
    return f"{minutes} minutes"


def answer_text(ticket: SupportTicket, targets: SupportTargets, now: datetime) -> str | None:
    """What we can say about when they hear from us; nothing once they did."""
    due = answer_due(ticket, targets)
    if due is None:
        return None
    if due < now:
        return "This takes longer than it should, and we're sorry. You can pass it on to a senior member of our team."
    return f"We aim to answer within {_span(targets.first_answer_minutes[ticket.priority])}."


# ---- what the person who asked can do -------------------------------------------------------------------------


def can_do(ticket: SupportTicket, targets: SupportTargets, now: datetime) -> dict[str, bool]:
    active, ended = is_active(ticket), ticket.status in ENDED
    since = ticket.resolved_at or ticket.updated_at
    passed_on = ticket.escalated_at is not None and (
        ticket.reopened_at is None or ticket.escalated_at > ticket.reopened_at
    )
    heard_from_us = ticket.first_answer_at is not None or ticket.resolution is not None
    return {
        "reply": active,
        "photo": active and len(ticket.photos) < PHOTOS_PER_TICKET,
        "escalate": active
        and ticket.status != "escalated"
        and not passed_on
        and (heard_from_us or is_overdue(ticket, targets, now)),
        "reopen": ended
        and ticket.reopened < TIMES_REOPENED
        and now <= since + timedelta(days=targets.reopen_days),
        "rate": ended and ticket.rating is None,
    }


# ---- who sees what --------------------------------------------------------------------------------------------


def said(ticket: SupportTicket) -> list[TicketMessage]:
    """What was written, with the answer of a ticket from before messages were kept."""
    if ticket.resolution and not any(m.sender == "team" for m in ticket.messages):
        before = TicketMessage(at=ticket.updated_at, sender="team", text=ticket.resolution)
        return sorted([*ticket.messages, before], key=lambda m: m.at)
    return ticket.messages


def _shared(ticket: SupportTicket, *, names: bool = False) -> dict[str, Any]:
    return {
        "id": ticket.id,
        "reference": reference_of(ticket),
        "order_id": ticket.order_id,
        "order_code": ticket.order_code,
        "restaurant_name": ticket.restaurant_name,
        "category": ticket.category,
        "category_label": label(ticket),
        "description": ticket.description,
        "lines": [line.model_dump() for line in ticket.lines],
        "photos": len(ticket.photos),
        "payment_reference": ticket.payment_reference,
        "status": ticket.status,
        "status_label": STATUS_IN_WORDS[ticket.status],
        "resolution": ticket.resolution,
        "messages": [
            {"at": m.at, "from": m.sender, "text": m.text, **({"by_name": m.by_name} if names else {})}
            for m in said(ticket)
        ],
        "resolved_at": ticket.resolved_at,
        "rating": ticket.rating,
        "rating_comment": ticket.rating_comment,
        "created_at": ticket.created_at,
        "updated_at": ticket.updated_at,
    }


def _as_asked(ticket: SupportTicket) -> dict[str, Any]:
    """The two requests that are made with a button, in the words of whoever pressed it."""
    if ticket.emergency:
        return {"category_label": "Emergency", "description": ticket.description.removeprefix(EMERGENCY)}
    if ticket.description.startswith(CLOSE_ACCOUNT):
        return {"category_label": "Closing my account", "description": "Please close my account."}
    return {}


def own_view(
    ticket: SupportTicket,
    targets: SupportTargets,
    now: datetime,
    *,
    refund: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """For the person who asked. How urgent the team finds it, its notes and what the shop says stay inside."""
    return {
        **_shared(ticket),
        **_as_asked(ticket),
        "refund": refund,
        "answer_text": answer_text(ticket, targets, now),
        "can": can_do(ticket, targets, now),
    }


def things_now(ticket: SupportTicket, order: Order | None) -> list[dict[str, Any]]:
    """The things a request is about, at their place in the order as it is now. When something was sold out in between
    (domain/changes.py) the others moved up, and what came off the order has no place any more."""
    found = []
    for thing in ticket.lines:
        names = [line.name for line in order.lines] if order else []
        same = names[thing.line : thing.line + 1] == [thing.name]
        at = thing.line if same or order is None else names.index(thing.name) if thing.name in names else None
        found.append({**thing.model_dump(), "line": at})
    return found


def still_missing(
    ticket: SupportTicket, order: Order, refunds: Iterable[Mapping[str, Any]]
) -> list[dict[str, int]]:
    """What of the things that a request is about has not been given back since they wrote (`refunds`: those of the order that
    count), and still can be."""
    ever: Counter[int] = Counter()
    since: Counter[int] = Counter()
    for refund in refunds:
        for line in refund["lines"]:
            ever[line["line"]] += line["quantity"]
            if refund["created_at"] >= ticket.created_at:
                since[line["line"]] += line["quantity"]
    found = []
    for thing in things_now(ticket, order):
        at = thing["line"]
        if at is not None and at < len(order.lines):
            left = min(thing["quantity"] - since[at], order.lines[at].quantity - ever[at])
            if left > 0:
                found.append({"line": at, "quantity": left})
    return found


def team_view(
    ticket: SupportTicket,
    targets: SupportTargets,
    now: datetime,
    *,
    refund: Mapping[str, Any] | None = None,
    order: Order | None = None,
    rider_name: str | None = None,
) -> dict[str, Any]:
    overdue = is_overdue(ticket, targets, now)
    return {
        **ticket.model_dump(exclude={"photos", "waits_since", "shop_response", "refund_steps"}),
        **_shared(ticket, names=True),
        "description": ticket.description.removeprefix(EMERGENCY).removeprefix(CLOSE_ACCOUNT).strip(),
        "lines": things_now(ticket, order),
        "rider_name": rider_name,
        "refund": refund,
        "shop_response": ticket.shop_response.model_dump() if ticket.shop_response else None,
        "waiting_since": waiting_since(ticket),
        "answer_due_at": answer_due(ticket, targets),
        "solve_due_at": solve_due(ticket, targets),
        "overdue": overdue,
    }


def shop_view(ticket: SupportTicket) -> dict[str, Any]:
    """A complaint as the shop reads it: what was wrong with which order, and nothing about who the customer is."""
    return {
        "id": ticket.id,
        "reference": reference_of(ticket),
        "order_id": ticket.order_id,
        "order_code": ticket.order_code,
        "category": ticket.category,
        "category_label": label(ticket),
        "lines": [line.model_dump() for line in ticket.lines],
        "text": without_contacts(ticket.description),
        "status": ticket.status,
        "created_at": ticket.created_at,
        "shop_response": ticket.shop_response.model_dump() if ticket.shop_response else None,
        "can_reply": is_active(ticket),
    }


def without_contacts(text: str) -> str:
    """People write their phone number into anything."""
    return _NUMBERS.sub("(number hidden)", _EMAILS.sub("(email hidden)", text))


def without_person(names: Iterable[str | None], places: Iterable[str | None]) -> Callable[[str], str]:
    """Takes somebody out of what others wrote about them: their name and where they live, and every number and address."""
    words = {word for name in names for word in re.findall(r"\w{3,}", name or "")}
    doors = {place.strip() for place in places if place and len(place.split()) > 1}
    known = "|".join(re.escape(k) for k in sorted(words | doors, key=len, reverse=True))
    about_them = re.compile(rf"(?<!\w)(?:{known})(?!\w)", re.IGNORECASE) if known else None

    def clean(text: str) -> str:
        text = without_contacts(text)
        return about_them.sub("(removed)", text) if about_them else text

    return clean


def by_urgency(tickets: Iterable[SupportTicket], targets: SupportTargets) -> list[SupportTicket]:
    """A rider in trouble first, then what is due soonest."""

    def due(ticket: SupportTicket) -> datetime:
        times = [t for t in (answer_due(ticket, targets), solve_due(ticket, targets)) if t is not None]
        return min(times, default=ticket.created_at)

    return sorted(tickets, key=lambda t: (not t.emergency, -PRIORITIES.index(t.priority), due(t)))


# ---- figures --------------------------------------------------------------------------------------------------


def figures(tickets: Iterable[SupportTicket], targets: SupportTargets, now: datetime) -> dict[str, Any]:
    """How the desk is doing: from the requests that were opened in a period."""
    asked = [t for t in tickets if t.category in REQUESTS]
    answered = [t for t in asked if t.first_answer_at is not None]
    solved = [t for t in asked if t.resolved_at is not None]
    judged = [ok for ok in (in_time(t, targets, now) for t in asked) if ok is not None]
    stars = [t.rating for t in asked if t.rating is not None]
    kinds: dict[str, int] = {}
    people: dict[str, dict[str, Any]] = {}
    for t in asked:
        kinds[t.category] = kinds.get(t.category, 0) + 1
        if t.assigned_to is None:
            continue
        person = people.setdefault(
            t.assigned_to, {"uid": t.assigned_to, "name": None, "requests": 0, "solved": 0, "stars": []}
        )
        person["name"] = t.assigned_name or person["name"]
        person["requests"] += 1
        person["solved"] += t.resolved_at is not None
        if t.rating is not None:
            person["stars"].append(t.rating)
    return {
        "opened": len(asked),
        "solved": len(solved),
        "first_answer_minutes": round(
            median((t.first_answer_at - t.created_at).total_seconds() / 60 for t in answered)  # type: ignore[operator]
        )
        if answered
        else None,
        "solve_hours": round(
            median((t.resolved_at - t.created_at).total_seconds() / 3600 for t in solved),  # type: ignore[operator]
            1,
        )
        if solved
        else None,
        "on_time_percent": round(100 * sum(judged) / len(judged)) if judged else None,
        "overdue": sum(is_overdue(t, targets, now) for t in asked),
        "rating": round(sum(stars) / len(stars), 1) if stars else None,
        "ratings": len(stars),
        "by_category": [
            {"category": k, "label": IN_WORDS[k], "count": n}  # type: ignore[index]
            for k, n in sorted(kinds.items(), key=lambda kv: -kv[1])
        ],
        "by_person": [
            {
                **{k: p[k] for k in ("uid", "name", "requests", "solved")},
                "rating": round(sum(p["stars"]) / len(p["stars"]), 1) if p["stars"] else None,
            }
            for p in sorted(people.values(), key=lambda p: -p["requests"])
        ],
    }
