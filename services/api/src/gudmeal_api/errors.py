"""Domain error hierarchy. Every error maps to a stable machine-readable `code` and HTTP status."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

#: What the checks of the input call it, and what people call it.
_PLAIN = {
    "a valid integer": "a whole number",
    "a valid number": "a number",
    "a valid string": "text",
    "greater than or equal to": "at least",
    "less than or equal to": "at most",
    " after validation": "",
}
#: Fields whose own names say nothing to people.
_CALLED = {
    "avg_prep_minutes": "the preparation time in minutes",
    "prep_minutes": "the preparation time in minutes",
    "open": "the opening time",
    "close": "the closing time",
    "closed_dates": "the days you are closed",
    "min_order_kobo": "the smallest order",
    "unit_label": "the size",
}


def what_is_wrong(errors: Sequence[Mapping[str, Any]]) -> str:
    """Input that was refused before any rule saw it, in a sentence for whoever filled it in: "Please check minutes: it should
    be at most 180". Our own checks bring their own sentence."""
    first = errors[0] if errors else {}
    text = str(first.get("msg") or "")
    if text.startswith("Value error, "):
        return text.removeprefix("Value error, ")
    names = [part for part in list(first.get("loc") or [])[1:] if isinstance(part, str)]
    if not names:
        return "Please check what you entered"
    field = _CALLED.get(names[-1]) or names[-1].removesuffix("_kobo").replace("_", " ")
    if first.get("type") == "missing":
        return f"Please fill in: {field}"
    if first.get("type") in ("literal_error", "enum"):
        return f"Please choose from the list: {field}"
    rule = "" if "pattern" in text else text.partition(" should ")[2].partition(", ")[0]
    for theirs, ours in _PLAIN.items():
        rule = rule.replace(theirs, ours)
    return f"Please check {field}: it should {rule}" if rule else f"Please check {field}"


class DomainError(Exception):
    code = "domain_error"
    status_code = 400

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": self.details}


class Unauthenticated(DomainError):
    code = "unauthenticated"
    status_code = 401


class PermissionDenied(DomainError):
    code = "permission_denied"
    status_code = 403


class AccountBlocked(PermissionDenied):
    """Our team has blocked this customer: they place no new orders."""

    code = "account_blocked"


class OwnRequest(PermissionDenied):
    """They asked for this themselves: somebody else on the team has to agree to it."""

    code = "own_request"


class NotFound(DomainError):
    code = "not_found"
    status_code = 404


class Conflict(DomainError):
    code = "conflict"
    status_code = 409


class InvalidTransition(Conflict):
    code = "invalid_transition"


class NotReady(InvalidTransition):
    """A rider wants to collect an order the shop has not marked ready."""

    code = "not_ready"


class NotYourDelivery(InvalidTransition):
    """The order was taken off this rider (their app may not know yet)."""

    code = "not_your_delivery"


class OrderStopped(InvalidTransition):
    """A rider goes on with an order that was called off, or that our team looks into: the team has to hear where it is.
    The same answer for the apps."""


class RiderNotSuitable(Conflict):
    """The team chose a rider who should not get this order; `details.problems` says why. They may insist."""

    code = "rider_not_suitable"


class StillRunning(Conflict):
    """The payment provider has not finished with it: nobody can say yet how it ended."""

    code = "still_running"


class NoLongerAvailable(Conflict):
    """An order that waits for its payment cannot be made any more; `details.items` names what is sold out."""

    code = "no_longer_available"


class AlreadyDecided(Conflict):
    """What to do about something that is sold out was decided before; `details.state` says how."""

    code = "already_decided"


class VersionConflict(Conflict):
    """Somebody else saved the same document in the meantime."""

    code = "version_conflict"


class QuoteExpired(Conflict):
    code = "quote_expired"


class PriceChanged(Conflict):
    code = "price_changed"


class RestaurantUnavailable(Conflict):
    code = "restaurant_unavailable"


class ItemUnavailable(Conflict):
    code = "item_unavailable"


class OutOfDeliveryArea(Conflict):
    code = "out_of_delivery_area"


class IdempotencyConflict(Conflict):
    code = "idempotency_conflict"


class ValidationFailed(DomainError):
    code = "validation_failed"
    status_code = 422


class IncorrectCode(ValidationFailed):
    """A wrong confirmation code. Only wrong codes count against the code limit."""

    code = "incorrect_code"


class CodeNeeded(IncorrectCode):
    """No code was given where one is needed. The same answer for the apps, but it is not a guess."""


class DearerReplacement(ValidationFailed):
    """A shop offers something that costs more than what is sold out; `details.difference_kobo` says how much. It may
    give the difference itself."""

    code = "dearer_replacement"


class VoucherInvalid(ValidationFailed):
    code = "voucher_invalid"


class RateLimited(DomainError):
    code = "rate_limited"
    status_code = 429


class PaymentProviderError(DomainError):
    code = "payment_provider_error"
    status_code = 502


class ServiceUnavailable(DomainError):
    code = "service_unavailable"
    status_code = 503
