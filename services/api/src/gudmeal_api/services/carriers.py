"""What Yummy Chops owes the transport companies that carry waybills between cities, and paying them."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from ..errors import Conflict, NotFound, ValidationFailed
from ..ledger import ledger as postings
from ..ledger.audit import AuditLog
from ..ledger.db import Database
from ..ledger.ledger import LedgerService
from ..ledger.tables import FinancialTransaction
from ..repositories import Repositories
from ..security.rbac import Permission, Principal, require


class CarrierPayoutInput(BaseModel):
    amount_kobo: int = Field(gt=0, le=1_000_000_000)
    bank_reference: str = Field(min_length=4, max_length=120)


class CarrierService:
    def __init__(self, *, repos: Repositories, db: Database, ledger: LedgerService) -> None:
        self.repos = repos
        self.db = db
        self.ledger = ledger

    async def balances(self, principal: Principal) -> dict[str, Any]:
        """Finance view: the carriers we owe money to."""
        require(principal, Permission.PAYOUTS_APPROVE)
        async with self.db.session() as s:
            accounts = await self.ledger.balances(s, "liability:carrier:")
        network = await self.repos.get_waybill_network()
        carriers = [
            {
                "carrier_id": cid,
                "name": (c.name if (c := network.carrier(cid)) else cid),
                "owed_kobo": a["balance_kobo"],
            }
            for a in accounts
            if (cid := a["account"].rsplit(":", 1)[1]) and a["balance_kobo"]
        ]
        return {"carriers": carriers, "total_owed_kobo": sum(c["owed_kobo"] for c in carriers)}

    async def record_payout(
        self, principal: Principal, carrier_id: str, data: CarrierPayoutInput, idempotency_key: str
    ) -> dict[str, Any]:
        """Finance paid a line-haul carrier by bank transfer (amount checked against what we owe them). A transfer goes on our
        books once: its reference says so when a colleague, or a page that was loaded again, sends it anew."""
        require(principal, Permission.PAYOUTS_APPROVE)
        if (await self.repos.get_waybill_network()).carrier(carrier_id) is None:
            raise NotFound("Carrier not found")
        account, theirs = postings.carrier_account(carrier_id), f"carrier-payout:{carrier_id}:"
        key, reference = theirs + idempotency_key, data.bank_reference.strip()
        txn = FinancialTransaction
        async with self.db.transaction() as s:
            await self.ledger.lock_account(s, account)
            owed = await self.ledger.balance(s, account)
            made = await s.execute(
                select(txn.id, txn.idempotency_key).where(
                    txn.idempotency_key.startswith(theirs, autoescape=True),
                    or_(txn.idempotency_key == key, func.lower(txn.reference) == reference.lower()),
                )
            )
            on_our_books = {its_key: txn_id for txn_id, its_key in made}
            if key in on_our_books:
                return {"transaction_id": on_our_books[key], "recorded": False, "owed_kobo": owed}
            if on_our_books:
                raise Conflict(
                    f"The transfer {reference} is on our books already, so nothing was changed",
                    details={"reference": reference},
                )
            if data.amount_kobo > owed:
                raise ValidationFailed("That is more than we owe this carrier", details={"owed_kobo": owed})
            txn_id, created = await self.ledger.post(
                s,
                kind="carrier_payout",
                idempotency_key=key,
                postings=postings.payout_made("carrier", carrier_id, data.amount_kobo),
                created_by=principal.uid,
                reference=reference,
                description="Carrier payout",
            )
            if created:
                AuditLog.add(
                    s,
                    actor_id=principal.uid,
                    actor_roles=principal.audit_roles(),
                    action="carrier.paid",
                    resource_type="carrier",
                    resource_id=carrier_id,
                    details={"amount_kobo": data.amount_kobo, "reference": reference},
                )
            balance = await self.ledger.balance(s, account)
        return {"transaction_id": txn_id, "recorded": created, "owed_kobo": balance}
