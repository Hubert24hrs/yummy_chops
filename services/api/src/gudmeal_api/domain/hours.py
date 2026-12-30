"""Opening hours evaluated in the restaurant's local time zone (Africa/Lagos by default)."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator

LAGOS = ZoneInfo("Africa/Lagos")
SoldOutFor = Literal["changed", "today"]  # until somebody changes it, or only for today
#: Late shops are still open at midnight: for them "today" goes on until the early morning.
NEW_DAY = time(5, 0)


def tomorrow_morning(now: datetime) -> datetime:
    """When what is sold out "for today" is there again."""
    local = now.astimezone(LAGOS)
    day = local.date() + timedelta(days=1 if local.time() >= NEW_DAY else 0)
    return datetime.combine(day, NEW_DAY, LAGOS).astimezone(UTC)


def availability(available: bool, until: SoldOutFor = "changed") -> dict[str, Any]:
    """What to save when something has run out or is there again. Always both fields: an old "until" would bring back
    what has just run out."""
    back = tomorrow_morning(datetime.now(UTC)) if not available and until == "today" else None
    return {"is_available": available, "sold_out_until": back}


def known_zone(name: str) -> ZoneInfo | None:
    """The time zone called `name` (e.g. "Africa/Lagos"), or None when there is no such zone."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):  # unknown or malformed name, or a folder of zones
        return None


# A shop that closes at midnight. The time fields partners fill in cannot say 24:00, so they type 23:59; without this such a
# shop refused orders for the last minute of every day.
MIDNIGHT = frozenset({"24:00", "23:59"})


def _parse_hhmm(value: str) -> time:
    hours, minutes = value.split(":")
    h, m = int(hours), int(minutes)
    return time.max if h == 24 else time(h, m)


class TimeRange(BaseModel):
    open: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    close: str = Field(pattern=r"^(([01]\d|2[0-3]):[0-5]\d|24:00)$")

    @property
    def overnight(self) -> bool:
        return _parse_hhmm(self.close) <= _parse_hhmm(self.open)


class OpeningHours(BaseModel):
    """`weekly[0]` is Monday … `weekly[6]` is Sunday. Ranges may cross midnight (e.g. 18:00–02:00)."""

    timezone: str = "Africa/Lagos"
    weekly: dict[int, list[TimeRange]] = Field(default_factory=dict)
    closed_dates: list[str] = Field(default_factory=list)  # ISO dates, local time

    @field_validator("weekly")
    @classmethod
    def _valid_days(cls, v: dict[int, list[TimeRange]]) -> dict[int, list[TimeRange]]:
        if any(day not in range(7) for day in v):
            raise ValueError("weekday keys must be 0..6")
        return v

    @classmethod
    def every_day(cls, open_: str, close: str) -> OpeningHours:
        return cls(weekly={d: [TimeRange(open=open_, close=close)] for d in range(7)})

    def tz(self) -> ZoneInfo | None:
        """The shop's time zone. None when the stored name is not a zone we know: the shop then counts as closed
        (partners' input is checked when it is saved, see `RestaurantSettingsInput`)."""
        return known_zone(self.timezone)


def is_open(hours: OpeningHours, at: datetime) -> bool:
    if at.tzinfo is None:
        raise ValueError("`at` must be timezone-aware")
    tz = hours.tz()
    if tz is None:  # one shop's bad time zone must never take the whole catalogue down
        return False
    local = at.astimezone(tz)
    if local.date().isoformat() in hours.closed_dates:
        return False
    now_t = local.time()
    for rng in hours.weekly.get(local.weekday(), []):
        o, c = _parse_hhmm(rng.open), _parse_hhmm(rng.close)
        if rng.overnight:
            if now_t >= o:
                return True
        elif o <= now_t and (now_t < c or rng.close in MIDNIGHT):
            return True
    # An overnight range that started yesterday may still be running.
    yesterday = (local.weekday() - 1) % 7
    for rng in hours.weekly.get(yesterday, []):
        if rng.overnight and now_t < _parse_hhmm(rng.close):
            return True
    return False


def scheduled_start(hours: OpeningHours, wanted: datetime, lead: timedelta, now: datetime) -> datetime:
    """When a shop should start on an order the customer wants at `wanted`: `lead` (preparing it and riding there)
    before, but never before now and never before the shop opens. The shop must be open at `wanted`."""
    start = max(wanted - lead, now)
    return next_opening(hours, start) or start


def opening(hours: OpeningHours, now: datetime) -> dict[str, Any]:
    """What everybody reads of a shop's hours: whether it is open now, and if not, when it opens (None: not within a week)."""
    open_now = is_open(hours, now)
    return {"is_open": open_now, "next_opening_at": None if open_now else next_opening(hours, now)}


def next_opening(hours: OpeningHours, after: datetime, horizon_days: int = 7) -> datetime | None:
    """Earliest opening time strictly after `after` (UTC), or None if closed for the horizon."""
    if is_open(hours, after):
        return after
    tz = hours.tz()
    if tz is None:
        return None
    local = after.astimezone(tz)
    candidates: list[datetime] = []
    for offset in range(horizon_days + 1):
        day = (local + timedelta(days=offset)).date()
        if day.isoformat() in hours.closed_dates:
            continue
        for rng in hours.weekly.get(day.weekday(), []):
            start = datetime.combine(day, _parse_hhmm(rng.open), tzinfo=tz)
            if start > local:
                candidates.append(start)
    return min(candidates).astimezone(UTC) if candidates else None
