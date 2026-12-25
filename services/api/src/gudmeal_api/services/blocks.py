"""Customers our team has blocked place no new orders and pay for none. What they have ordered already goes on, and they can
still write to support. The Command Centre's page of a customer sets it (services/people.py)."""

from __future__ import annotations

from ..domain.wording import CARE_EMAIL
from ..errors import AccountBlocked
from ..repositories import Repositories


async def ensure_may_order(repos: Repositories, uid: str) -> None:
    if await repos.blocked_customers.get(uid) is not None:
        raise AccountBlocked(
            f"Your account can't place orders right now. Please write to us under Help, or to {CARE_EMAIL}."
        )
