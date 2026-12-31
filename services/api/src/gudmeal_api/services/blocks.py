"""Customers our team has blocked place no new orders and pay for none. What they have ordered already goes on, and they can
still write to support. The Command Centre's page of a customer sets it (services/people.py).

Whoever signs out is a new guest (ADR-0032), so a block also knows their phone number and e-mail address: as marks, which can
be compared but not read, and which outlive a deleted account."""

from __future__ import annotations

import hmac
import re
from collections.abc import Callable, Iterable, Sequence
from itertools import batched

from ..domain.models import BlockedCustomer
from ..domain.people import international
from ..domain.wording import CARE_EMAIL
from ..errors import AccountBlocked
from ..repositories import Repositories


class Blocks:
    def __init__(self, repos: Repositories, secret: str) -> None:
        self.repos = repos
        self._secret = secret.encode()

    def marks(self, phones: Iterable[str | None], emails: Iterable[str | None] = ()) -> list[str]:
        numbers = {international(p) or re.sub(r"\D", "", p) for p in phones if p}
        known = {f"phone:{n}" for n in numbers if n} | {f"email:{e.strip().casefold()}" for e in emails if e}
        return sorted(hmac.new(self._secret, k.encode(), "sha256").hexdigest() for k in known)

    async def ensure_may_order(
        self, uid: str, *, phones: Iterable[str | None] = (), emails: Iterable[str | None] = ()
    ) -> None:
        """`phones`, `emails`: of the account, and the number they give for the order."""
        if await self.repos.blocked_customers.get(uid) or await self.known_by(self.marks(phones, emails)):
            raise AccountBlocked(
                f"Your account can't place orders right now. Please write to us under Help, or to {CARE_EMAIL}."
            )

    async def known_by(self, marks: Sequence[str]) -> list[BlockedCustomer]:
        found: dict[str, BlockedCustomer] = {}
        for some in batched(marks, 30):
            for block in await self.repos.blocked_customers.find(
                where=[("marks", "array_contains_any", list(some))], limit=50
            ):
                found[block.uid] = block
        return list(found.values())

    async def forget(self, uid: str, clean: Callable[[str], str]) -> None:
        """They deleted their account. The block stays, and knows them by their marks alone."""
        block = await self.repos.blocked_customers.get(uid)
        if block is not None and block.marks:
            await self.repos.blocked_customers.update(uid, {"reason": clean(block.reason)})
        elif block is not None:
            await self.repos.blocked_customers.delete(uid)
