"""What came in, what went out and what is left of a period, from the books (ADR-0041)."""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select

from ..domain.hours import LAGOS
from ..domain.money import kobo_to_naira_decimal
from ..errors import ValidationFailed
from ..ledger.db import Database
from ..ledger.tables import FinancialAccount, FinancialTransaction, LedgerEntry
from ..security.rbac import Permission, Principal, require

MOST_DAYS = 366
MOST_ROWS = 50_000
#: The accounts in words. One that is not here is shown by its own name.
IN_WORDS = {
    "revenue:commission": "Commission from shops",
    "revenue:service_fee": "Service fees",
    "revenue:delivery": "Delivery, after the riders' pay",
    "revenue:plus": "Yummy Chops Plus",
    "revenue:waybill": "Waybills",
    "expense:refunds": "Refunds we bear",
    "expense:promotions": "Vouchers and offers we pay for",
    "expense:compensation": "Shops, riders and carriers paid for orders that ended early",
    "expense:delivery_subsidy": "Delivery that cost more than it brought",
    "expense:provider_fees": "The payment provider's fees",
    "expense:linehaul": "Transport between cities",
    "expense:waybill_riders": "Riders of waybills",
}


def _period(first: date, last: date) -> tuple[datetime, datetime]:
    """Whole days in Nigerian time, the last one included."""
    if last < first:
        raise ValidationFailed("The last day comes before the first one", details={"field": "to"})
    if (last - first).days >= MOST_DAYS:
        raise ValidationFailed("Choose at most one year", details={"field": "to"})
    start, end = (
        datetime.combine(first, time(), LAGOS),
        datetime.combine(last, time(), LAGOS) + timedelta(days=1),
    )
    return start.astimezone(UTC), end.astimezone(UTC)


class ReportService:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def money(self, principal: Principal, first: date, last: date) -> dict[str, Any]:
        require(principal, Permission.LEDGER_READ)
        since, until = _period(first, last)
        async with self.db.session() as s:
            rows = (
                await s.execute(
                    select(
                        FinancialAccount.code,
                        FinancialAccount.owner_type,
                        FinancialTransaction.kind,
                        LedgerEntry.direction,
                        func.sum(LedgerEntry.amount_kobo),
                    )
                    .join(LedgerEntry, LedgerEntry.account_id == FinancialAccount.id)
                    .join(FinancialTransaction, FinancialTransaction.id == LedgerEntry.transaction_id)
                    .where(FinancialTransaction.created_at >= since, FinancialTransaction.created_at < until)
                    .group_by(
                        FinancialAccount.code,
                        FinancialAccount.owner_type,
                        FinancialTransaction.kind,
                        LedgerEntry.direction,
                    )
                )
            ).all()
            counts = {
                kind: int(n)
                for kind, n in await s.execute(
                    select(FinancialTransaction.kind, func.count())
                    .where(FinancialTransaction.created_at >= since, FinancialTransaction.created_at < until)
                    .group_by(FinancialTransaction.kind)
                )
            }
        cash_in: dict[str, int] = defaultdict(int)
        cash_out: dict[str, int] = defaultdict(int)
        net: dict[str, int] = defaultdict(int)  # credits less debits
        owed: dict[str, int] = defaultdict(int)
        for code, owner, kind, direction, amount in rows:
            kobo = int(amount or 0)
            if code.startswith("cash:"):
                (cash_in if direction == "debit" else cash_out)[kind] += kobo
            signed = kobo if direction == "credit" else -kobo
            net[code] += signed
            if owner:
                owed[owner] += signed
        income = [_line(code, kobo) for code, kobo in sorted(net.items()) if code.startswith("revenue:")]
        costs = [_line(code, -kobo) for code, kobo in sorted(net.items()) if code.startswith("expense:")]
        fees = cash_out.pop("provider_fee", 0)
        refunded = cash_out.pop("refund", 0)
        sent_back = cash_in.pop("payout_returned", 0)  # by the bank of a shop or a rider
        return {
            "from": first.isoformat(),
            "to": last.isoformat(),
            "received_kobo": sum(cash_in.values()),
            "refunded_kobo": refunded,
            "provider_fees_kobo": fees,
            # Shops, riders and carriers; also the shares of split payments.
            "paid_out_kobo": sum(cash_out.values()) - sent_back,
            "income": income,
            "costs": costs,
            "result_kobo": sum(x["amount_kobo"] for x in income) - sum(x["amount_kobo"] for x in costs),
            "vat_kobo": net.get("liability:vat", 0),
            # How much more, or less, we owe each of them than at the start of the period; `customer`: paid for orders that
            # are not finished yet. What came in less what went out is always these four, the VAT and the result.
            "owed_change": {"customer": net.get("liability:customer_funds", 0)}
            | {kind: owed.get(kind, 0) for kind in ("restaurant", "rider", "carrier")},
            "orders_completed": counts.get("order_settlement", 0),
            "refunds": counts.get("refund", 0),
        }

    async def transactions_csv(self, principal: Principal, first: date, last: date) -> str:
        """Every line of the books of a period, for the accountant."""
        require(principal, Permission.LEDGER_READ)
        since, until = _period(first, last)
        async with self.db.session() as s:
            rows = (
                await s.execute(
                    select(
                        FinancialTransaction.created_at,
                        FinancialTransaction.id,
                        FinancialTransaction.kind,
                        FinancialTransaction.reference,
                        FinancialTransaction.description,
                        FinancialAccount.code,
                        LedgerEntry.direction,
                        LedgerEntry.amount_kobo,
                    )
                    .join(LedgerEntry, LedgerEntry.transaction_id == FinancialTransaction.id)
                    .join(FinancialAccount, FinancialAccount.id == LedgerEntry.account_id)
                    .where(FinancialTransaction.created_at >= since, FinancialTransaction.created_at < until)
                    .order_by(
                        FinancialTransaction.created_at, FinancialTransaction.id, LedgerEntry.direction.desc()
                    )
                    .limit(MOST_ROWS + 1)
                )
            ).all()
        if len(rows) > MOST_ROWS:
            raise ValidationFailed(
                f"That is more than {MOST_ROWS:,} lines. Choose fewer days", details={"field": "to"}
            )
        out = io.StringIO()
        sheet = csv.writer(out)
        sheet.writerow(
            ["Date", "Time", "Transaction", "Kind", "Reference", "Description", "Account", "Debit", "Credit"]
        )
        for at, txn_id, kind, reference, description, code, direction, kobo in rows:
            here = at.astimezone(LAGOS)
            naira = f"{kobo_to_naira_decimal(kobo):.2f}"
            texts = [_cell(x) for x in (txn_id, kind, reference or "", description, code)]
            sheet.writerow(
                [
                    here.date().isoformat(),
                    here.strftime("%H:%M:%S"),
                    *texts,
                    naira if direction == "debit" else "",
                    naira if direction == "credit" else "",
                ]
            )
        return out.getvalue()


def _line(code: str, kobo: int) -> dict[str, Any]:
    name = code.split(":", 1)[1]
    return {
        "key": name,
        "label": IN_WORDS.get(code, name.replace("_", " ").capitalize()),
        "amount_kobo": kobo,
    }


def _cell(text: str) -> str:
    """A text that a spreadsheet would run as a formula stays a text."""
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text
