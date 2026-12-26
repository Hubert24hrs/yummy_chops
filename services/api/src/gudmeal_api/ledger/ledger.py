"""Double-entry ledger service and posting builders.

Every business money movement is a `FinancialTransaction` with ≥2 `LedgerEntry` rows whose debits equal
credits. Postings are idempotent by key, so retries (webhooks, events, jobs) never double-post.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import ColumnElement, and_, case, func, or_, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain.models import Order
from .tables import FinancialAccount, FinancialTransaction, LedgerEntry, new_id

Direction = Literal["debit", "credit"]

ACCOUNT_TYPE_BY_PREFIX = {
    "cash": "asset",
    "receivable": "asset",
    "liability": "liability",
    "revenue": "revenue",
    "expense": "expense",
    "equity": "equity",
}
DEBIT_NORMAL = {"asset", "expense"}


class LedgerError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Posting:
    account: str
    direction: Direction
    amount_kobo: int


def account_type(code: str) -> str:
    prefix = code.split(":", 1)[0]
    try:
        return ACCOUNT_TYPE_BY_PREFIX[prefix]
    except KeyError as exc:
        raise LedgerError(f"Unknown account prefix in {code!r}") from exc


# Accounts that belong to one person or business: (prefix, kind) -> owner_type = kind, owner_id = 3rd part.
OWNED_ACCOUNTS = {
    ("liability", "restaurant"),  # owed to a merchant
    ("liability", "rider"),  # owed to a rider (delivery pay)
    ("liability", "carrier"),  # owed to a line-haul carrier for interstate waybills
}


#: What an order brings a shop or a rider in the end, and what is taken back of it. Being paid out is not among it.
OF_AN_ORDER = ("order_settlement", "compensation", "refund", "chargeback")


def rider_account(uid: str) -> str:
    return f"liability:rider:{uid}"


def carrier_account(carrier_id: str) -> str:
    return f"liability:carrier:{carrier_id}"


def _owner(code: str) -> tuple[str | None, str | None]:
    parts = code.split(":")
    if len(parts) == 3 and (parts[0], parts[1]) in OWNED_ACCOUNTS and parts[2]:
        return parts[1], parts[2]
    return None, None


def validate_postings(postings: Sequence[Posting]) -> None:
    if len(postings) < 2:
        raise LedgerError("A transaction needs at least two entries")
    debit = credit = 0
    for p in postings:
        if not isinstance(p.amount_kobo, int) or isinstance(p.amount_kobo, bool) or p.amount_kobo <= 0:
            raise LedgerError(f"Entry amounts must be positive integers (got {p.amount_kobo!r})")
        account_type(p.account)
        if p.direction == "debit":
            debit += p.amount_kobo
        elif p.direction == "credit":
            credit += p.amount_kobo
        else:
            raise LedgerError(f"Invalid direction {p.direction!r}")
    if debit != credit:
        raise LedgerError(f"Unbalanced transaction: debits {debit} != credits {credit}")


def net(postings: Sequence[Posting]) -> list[Posting]:
    """Merge postings per account/direction and drop zero amounts (helper for builders)."""
    merged: dict[tuple[str, str], int] = {}
    for p in postings:
        if p.amount_kobo == 0:
            continue
        merged[(p.account, p.direction)] = merged.get((p.account, p.direction), 0) + p.amount_kobo
    return [Posting(a, d, amt) for (a, d), amt in merged.items()]  # type: ignore[arg-type]


# ------------------------------------------------------------------------------------------------
# Posting builders (pure)
# ------------------------------------------------------------------------------------------------


def payment_captured(provider: str, amount_kobo: int) -> list[Posting]:
    return [
        Posting(f"cash:{provider}", "debit", amount_kobo),
        Posting("liability:customer_funds", "credit", amount_kobo),
    ]


def split_settled(provider: str, restaurant_id: str, amount_kobo: int) -> list[Posting]:
    """A split card payment: the provider sent the business's share straight to its bank account, so the business has
    been paid that much already (like a payout made through the provider). When the order completes its earning is
    credited and the two cancel out; if the order is refunded first, the business owes its share back
    (docs/adr/0028-business-branches-and-split-payments.md)."""
    return [
        Posting(f"liability:restaurant:{restaurant_id}", "debit", amount_kobo),
        Posting(f"cash:{provider}", "credit", amount_kobo),
    ]


def order_completed(order: Order) -> list[Posting]:
    """Recognise revenue and payables when an order completes (see docs/architecture/payments-and-ledger.md)."""
    b, s = order.breakdown, order.settlement
    total = b.total_kobo
    delivery_margin = b.delivery_fee_kobo - s.rider_pay_kobo
    postings = [
        Posting("liability:customer_funds", "debit", total),
        Posting("expense:promotions", "debit", s.platform_funded_discount_kobo),
        Posting(f"liability:restaurant:{order.restaurant_id}", "credit", s.restaurant_earning_kobo),
        Posting("liability:vat", "credit", b.vat_kobo),
        Posting("revenue:commission", "credit", s.commission_kobo),
        Posting("revenue:service_fee", "credit", b.service_fee_kobo + b.small_order_fee_kobo),
    ]
    if order.rider_id and s.rider_pay_kobo:
        postings.append(Posting(f"liability:rider:{order.rider_id}", "credit", s.rider_pay_kobo))
    else:
        delivery_margin = b.delivery_fee_kobo  # no rider (pickup) → nothing owed for delivery
    if delivery_margin >= 0:
        postings.append(Posting("revenue:delivery", "credit", delivery_margin))
    else:
        postings.append(Posting("expense:delivery_subsidy", "debit", -delivery_margin))
    result = net(postings)
    validate_postings(result)
    return result


def refund_issued(
    *,
    provider: str,
    amount_kobo: int,
    stage: Literal["before_completion", "after_completion"],
    liability: Literal["restaurant", "platform"],
    restaurant_id: str,
    parts: Mapping[str, int] | None = None,
    beyond_kobo: int = 0,
    twice_kobo: int = 0,
    order: Order | None = None,
) -> list[Posting]:
    """Refund the way the customer paid: the money leaves the provider. Until an order completes, its money is the
    customer's own. Afterwards every part is taken from where the completion put it (ADR-0041); `beyond_kobo` of it was
    never in the order's price, so that is the customer's own still. `twice_kobo` had gone back before, from us or from
    their bank: that is our loss, at any time. A refund from before the parts were kept takes all of it from whoever bears
    it."""
    money = Posting(f"cash:{provider}", "credit", amount_kobo)
    twice = Posting("expense:refunds", "debit", twice_kobo)
    if stage == "before_completion":
        result = net([Posting("liability:customer_funds", "debit", amount_kobo - twice_kobo), twice, money])
        validate_postings(result)
        return result
    if (
        parts is not None
        and order is not None
        and sum(parts.values()) + beyond_kobo + twice_kobo == amount_kobo
    ):
        beyond = Posting("liability:customer_funds", "debit", beyond_kobo)
        result = net([*_taken_back(order, parts, liability), beyond, twice, money])
        validate_postings(result)
        return result
    account = f"liability:restaurant:{restaurant_id}" if liability == "restaurant" else "expense:refunds"
    return [Posting(account, "debit", amount_kobo), money]


def _taken_back(order: Order, parts: Mapping[str, int], liability: str) -> list[Posting]:
    """Where the parts of a completed order's refund come from. A shop at fault gives back what it earned on the food:
    our commission on that food, and our part of a voucher, go back with it. The rest is ours to bear, as the shop never
    had it."""
    food, delivery = parts.get("food", 0), parts.get("delivery", 0)
    service, vat = parts.get("service", 0), parts.get("vat", 0)
    b, s = order.breakdown, order.settlement
    postings = [Posting("liability:vat", "debit", vat)]
    if order.is_waybill:  # its fees are not kept apart in the books
        return [*postings, Posting("expense:refunds", "debit", food + delivery + service)]
    postings += [
        Posting("revenue:service_fee", "debit", service),
        Posting("expense:refunds", "debit", delivery),
    ]
    if liability != "restaurant" or not food:
        return [*postings, Posting("expense:refunds", "debit", food)]
    paid = b.subtotal_kobo - (b.discount_kobo - b.delivery_discount_kobo)  # for all of the food
    ours = s.platform_funded_discount_kobo
    if b.discount_funded_by == "platform":
        ours -= b.delivery_discount_kobo
    voucher = _share(ours, food, paid)
    commission = min(_share(s.commission_kobo, food, paid), food + voucher)
    return [
        *postings,
        Posting(f"liability:restaurant:{order.restaurant_id}", "debit", food + voucher - commission),
        Posting("revenue:commission", "debit", commission),
        Posting("expense:promotions", "credit", voucher),
    ]


def _share(amount_kobo: int, part: int, whole: int) -> int:
    """`amount × part / whole`, rounded half-up."""
    return (2 * amount_kobo * part + whole) // (2 * whole) if whole > 0 else 0


def borne_by_us(order: Order, parts: Mapping[str, int]) -> list[Posting]:
    """The customer's bank took money back while the order was on its way, and the order arrived all the same. The shop and
    the rider are paid for it as for any other: what is missing among the customers' money is ours to bear, part by part."""
    missing = Posting("liability:customer_funds", "credit", sum(parts.values()))
    result = net([*_taken_back(order, parts, "platform"), missing])
    validate_postings(result)
    return result


def paid_all_the_same(
    *, restaurant_id: str, shop_kobo: int, rider_id: str | None, rider_kobo: int
) -> list[Posting]:
    """An order ended early, and neither the shop that cooked it nor the rider who came was to blame: Yummy Chops pays
    them, as the order itself earns them nothing."""
    postings = [
        Posting("expense:compensation", "debit", shop_kobo + rider_kobo),
        Posting(f"liability:restaurant:{restaurant_id}", "credit", shop_kobo),
    ]
    if rider_id:
        postings.append(Posting(rider_account(rider_id), "credit", rider_kobo))
    result = net(postings)
    validate_postings(result)
    return result


def carrier_paid_all_the_same(carrier_id: str, amount_kobo: int) -> list[Posting]:
    """A waybill came to nothing after the long haul: the company that drove the package is owed for that all the same."""
    postings = [
        Posting("expense:compensation", "debit", amount_kobo),
        Posting(carrier_account(carrier_id), "credit", amount_kobo),
    ]
    validate_postings(postings)
    return postings


def compensation_returned(paid: Mapping[str, int]) -> list[Posting]:
    """An order that had ended early did arrive: its settlement pays the shop and the rider in full, so what they were paid
    all the same (`paid`, by account) goes back."""
    result = net(
        [
            *(Posting(account, "debit", kobo) for account, kobo in paid.items()),
            Posting("expense:compensation", "credit", sum(paid.values())),
        ]
    )
    validate_postings(result)
    return result


def provider_fee(provider: str, amount_kobo: int) -> list[Posting]:
    """What the payment provider kept of a payment for itself."""
    return [
        Posting("expense:provider_fees", "debit", amount_kobo),
        Posting(f"cash:{provider}", "credit", amount_kobo),
    ]


def payout_made(
    owner_type: Literal["restaurant", "rider", "carrier"], owner_id: str, amount_kobo: int
) -> list[Posting]:
    return [
        Posting(f"liability:{owner_type}:{owner_id}", "debit", amount_kobo),
        Posting("cash:bank", "credit", amount_kobo),
    ]


def payout_returned(
    owner_type: Literal["restaurant", "rider"], owner_id: str, amount_kobo: int
) -> list[Posting]:
    """The bank sent a transfer back that is on the books as paid: the money is owed again."""
    return [
        Posting("cash:bank", "debit", amount_kobo),
        Posting(f"liability:{owner_type}:{owner_id}", "credit", amount_kobo),
    ]


def waybill_completed(order: Order) -> list[Posting]:
    """Recognise an interstate shipment when it is delivered: all fees (net of VAT) are waybill revenue, and the
    carrier's share of the line haul becomes an expense owed to the carrier. Riders who did the first and last mile
    were paid from their own legs (`leg_rider_pay`) when those finished."""
    if order.waybill is None:
        raise LedgerError("Not a waybill order")
    b, s = order.breakdown, order.settlement
    postings = net(
        [
            Posting("liability:customer_funds", "debit", b.total_kobo),
            Posting("liability:vat", "credit", b.vat_kobo),
            Posting("revenue:waybill", "credit", b.total_kobo - b.vat_kobo),
            Posting("expense:linehaul", "debit", s.carrier_cost_kobo),
            Posting(carrier_account(order.waybill.carrier_id), "credit", s.carrier_cost_kobo),
        ]
    )
    validate_postings(postings)
    return postings


def leg_rider_pay(rider_id: str, amount_kobo: int) -> list[Posting]:
    """A rider finished a waybill's first- or last-mile leg: their pay is a cost of the shipment."""
    return [
        Posting("expense:waybill_riders", "debit", amount_kobo),
        Posting(rider_account(rider_id), "credit", amount_kobo),
    ]


def plus_taken_back(
    provider: str, amount_kobo: int, *, before_kobo: int, paid_kobo: int, vat_kobo: int, twice_kobo: int = 0
) -> list[Posting]:
    """A bank took a payment for Yummy Chops Plus back, or a part of it: out of what the payment put on the books
    (`vat_kobo` of `paid_kobo` was VAT), `before_kobo` of which went back earlier. `twice_kobo`: more than it still had."""
    there = amount_kobo - twice_kobo
    vat = _share(vat_kobo, before_kobo + there, paid_kobo) - _share(vat_kobo, before_kobo, paid_kobo)
    postings = net(
        [
            Posting("revenue:plus", "debit", there - vat),
            Posting("liability:vat", "debit", vat),
            Posting("expense:refunds", "debit", twice_kobo),
            Posting(f"cash:{provider}", "credit", amount_kobo),
        ]
    )
    validate_postings(postings)
    return postings


def plus_paid(provider: str, amount_kobo: int, vat_kobo: int) -> list[Posting]:
    """Yummy Chops Plus paid (the price includes VAT)."""
    postings = net(
        [
            Posting(f"cash:{provider}", "debit", amount_kobo),
            Posting("revenue:plus", "credit", amount_kobo - vat_kobo),
            Posting("liability:vat", "credit", vat_kobo),
        ]
    )
    validate_postings(postings)
    return postings


# ------------------------------------------------------------------------------------------------
# Service
# ------------------------------------------------------------------------------------------------


class LedgerService:
    async def _ensure_accounts(self, session: AsyncSession, codes: set[str]) -> dict[str, str]:
        existing = {
            row.code: row.id
            for row in (
                await session.execute(select(FinancialAccount).where(FinancialAccount.code.in_(codes)))
            ).scalars()
        }
        missing = codes - existing.keys()
        if missing:
            dialect = session.bind.dialect.name if session.bind else "postgresql"
            insert_fn = postgresql.insert if dialect == "postgresql" else sqlite.insert
            rows = []
            for code in sorted(missing):
                owner_type, owner_id = _owner(code)
                rows.append(
                    {
                        "id": new_id(),
                        "code": code,
                        "type": account_type(code),
                        "owner_type": owner_type,
                        "owner_id": owner_id,
                        "currency": "NGN",
                        "is_active": True,
                    }
                )
            stmt = insert_fn(FinancialAccount).values(rows).on_conflict_do_nothing(index_elements=["code"])
            await session.execute(stmt)
            existing.update(
                {
                    row.code: row.id
                    for row in (
                        await session.execute(
                            select(FinancialAccount).where(FinancialAccount.code.in_(missing))
                        )
                    ).scalars()
                }
            )
        return existing

    async def post(
        self,
        session: AsyncSession,
        *,
        kind: str,
        idempotency_key: str,
        postings: Sequence[Posting],
        created_by: str,
        reference: str | None = None,
        order_id: str | None = None,
        description: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> tuple[str, bool]:
        """Post a balanced transaction. Returns (transaction_id, created). Idempotent by key."""
        validate_postings(postings)
        existing = await session.scalar(
            select(FinancialTransaction.id).where(FinancialTransaction.idempotency_key == idempotency_key)
        )
        if existing:
            return existing, False
        accounts = await self._ensure_accounts(session, {p.account for p in postings})
        txn_id = new_id()
        try:
            async with session.begin_nested():
                session.add(
                    FinancialTransaction(
                        id=txn_id,
                        kind=kind,
                        idempotency_key=idempotency_key,
                        reference=reference,
                        order_id=order_id,
                        description=description,
                        created_by=created_by,
                        meta=metadata or {},
                    )
                )
                await session.flush()
                session.add_all(
                    LedgerEntry(
                        transaction_id=txn_id,
                        account_id=accounts[p.account],
                        direction=p.direction,
                        amount_kobo=p.amount_kobo,
                    )
                    for p in postings
                )
                await session.flush()
        except IntegrityError:
            existing = await session.scalar(
                select(FinancialTransaction.id).where(FinancialTransaction.idempotency_key == idempotency_key)
            )
            if existing:
                return existing, False
            raise
        return txn_id, True

    async def credited(self, session: AsyncSession, idempotency_key: str) -> dict[str, int]:
        """What a transaction that is on the books put into each account; nothing when there is no such one."""
        rows = await session.execute(
            select(FinancialAccount.code, LedgerEntry.amount_kobo)
            .join(LedgerEntry, LedgerEntry.account_id == FinancialAccount.id)
            .join(FinancialTransaction, FinancialTransaction.id == LedgerEntry.transaction_id)
            .where(FinancialTransaction.idempotency_key == idempotency_key, LedgerEntry.direction == "credit")
        )
        return {code: int(kobo) for code, kobo in rows}

    async def compensated(self, session: AsyncSession, order_id: str) -> dict[str, int]:
        """What a shop and a rider have of an order that ended early, by account."""
        signed = case(
            (LedgerEntry.direction == "credit", LedgerEntry.amount_kobo), else_=-LedgerEntry.amount_kobo
        )
        rows = await session.execute(
            select(FinancialAccount.code, func.sum(signed))
            .join(LedgerEntry, LedgerEntry.account_id == FinancialAccount.id)
            .join(FinancialTransaction, FinancialTransaction.id == LedgerEntry.transaction_id)
            .where(
                FinancialTransaction.kind == "compensation",
                FinancialTransaction.order_id == order_id,
                FinancialAccount.type == "liability",
            )
            .group_by(FinancialAccount.code)
        )
        return {code: int(kobo) for code, kobo in rows if kobo}

    async def lock_account(self, session: AsyncSession, code: str) -> None:
        """Serialise money movements on one account (row lock on PostgreSQL; SQLite locks the database)."""
        await self._ensure_accounts(session, {code})
        await session.execute(
            select(FinancialAccount.id).where(FinancialAccount.code == code).with_for_update()
        )

    async def statement(self, session: AsyncSession, code: str, limit: int = 50) -> list[dict[str, Any]]:
        """Latest entries on one account, newest first, as money in or out for the account's owner."""
        acct = await session.scalar(select(FinancialAccount).where(FinancialAccount.code == code))
        if acct is None:
            return []
        stmt = (
            select(
                FinancialTransaction.id,
                FinancialTransaction.kind,
                FinancialTransaction.reference,
                FinancialTransaction.order_id,
                FinancialTransaction.description,
                FinancialTransaction.created_at,
                LedgerEntry.direction,
                LedgerEntry.amount_kobo,
            )
            .join(LedgerEntry, LedgerEntry.transaction_id == FinancialTransaction.id)
            .where(LedgerEntry.account_id == acct.id)
            .order_by(FinancialTransaction.created_at.desc(), FinancialTransaction.id)
            .limit(min(limit, 200))
        )
        increases = "debit" if acct.type in DEBIT_NORMAL else "credit"
        rows = (await session.execute(stmt)).all()
        return [
            {
                "id": txn_id,
                "kind": kind,
                "reference": reference,
                "order_id": order_id,
                "description": description,
                "created_at": created_at,
                "direction": "in" if direction == increases else "out",
                "amount_kobo": int(amount),
            }
            for txn_id, kind, reference, order_id, description, created_at, direction, amount in rows
        ]

    async def balance(self, session: AsyncSession, code: str) -> int:
        acct = await session.scalar(select(FinancialAccount).where(FinancialAccount.code == code))
        if acct is None:
            return 0
        signed = case(
            (LedgerEntry.direction == "debit", LedgerEntry.amount_kobo), else_=-LedgerEntry.amount_kobo
        )
        total = await session.scalar(
            select(func.coalesce(func.sum(signed), 0)).where(LedgerEntry.account_id == acct.id)
        )
        total = int(total or 0)
        return total if acct.type in DEBIT_NORMAL else -total

    async def earned_on(self, session: AsyncSession, code: str, order_ids: Sequence[str]) -> int:
        """What an account has of these orders in the end: what they brought, less what refunds took back. Being paid out
        changes nothing about it."""
        signed = case(
            (LedgerEntry.direction == "credit", LedgerEntry.amount_kobo), else_=-LedgerEntry.amount_kobo
        )
        total = 0
        for at in range(0, len(order_ids), 500):
            total += int(
                await session.scalar(
                    select(func.coalesce(func.sum(signed), 0))
                    .join(FinancialAccount, FinancialAccount.id == LedgerEntry.account_id)
                    .join(FinancialTransaction, FinancialTransaction.id == LedgerEntry.transaction_id)
                    .where(
                        FinancialAccount.code == code,
                        FinancialTransaction.kind.in_(OF_AN_ORDER),
                        FinancialTransaction.order_id.in_(list(order_ids[at : at + 500])),
                    )
                )
                or 0
            )
        return total

    async def earned_each(
        self, session: AsyncSession, code: str, order_ids: Sequence[str], rides: Sequence[str] = ()
    ) -> dict[str, int]:
        """The same, one by one; nothing for those that brought nothing. `rides`: a rider's jobs for a waybill. They are
        booked under the waybill, each with a settlement of its own."""
        signed = case(
            (LedgerEntry.direction == "credit", LedgerEntry.amount_kobo), else_=-LedgerEntry.amount_kobo
        )
        key, settled = (
            FinancialTransaction.idempotency_key,
            {f"order:{ride}:settlement": ride for ride in rides},
        )
        rows = await session.execute(
            select(FinancialTransaction.order_id, key, func.sum(signed))
            .join(LedgerEntry, LedgerEntry.transaction_id == FinancialTransaction.id)
            .join(FinancialAccount, FinancialAccount.id == LedgerEntry.account_id)
            .where(
                FinancialAccount.code == code,
                or_(
                    key.in_(list(settled)),
                    and_(
                        FinancialTransaction.kind.in_(OF_AN_ORDER),
                        FinancialTransaction.order_id.in_(list(order_ids)),
                    ),
                ),
            )
            .group_by(FinancialTransaction.order_id, key)
        )
        each: dict[str, int] = {}
        for order_id, booked, kobo in rows:
            job = settled.get(booked, order_id)
            each[job] = each.get(job, 0) + int(kobo)
        return each

    async def credited_since(self, session: AsyncSession, code: str, since: datetime) -> int:
        """Everything earned on an account since a moment (a rider's last week). Pay for an order that ended early, which
        arrived after all and was settled, counts once, and a withdrawal that the bank sent back is not earned again."""
        returned = and_(LedgerEntry.direction == "debit", FinancialTransaction.kind == "compensation")
        total = await session.scalar(
            select(
                func.coalesce(
                    func.sum(case((returned, -LedgerEntry.amount_kobo), else_=LedgerEntry.amount_kobo)), 0
                )
            )
            .join(FinancialAccount, FinancialAccount.id == LedgerEntry.account_id)
            .join(FinancialTransaction, FinancialTransaction.id == LedgerEntry.transaction_id)
            .where(
                FinancialAccount.code == code,
                or_(LedgerEntry.direction == "credit", returned),
                FinancialTransaction.kind != "payout_returned",
                LedgerEntry.created_at >= since,
            )
        )
        return int(total or 0)

    async def balances(self, session: AsyncSession, prefix: str | None = None) -> list[dict[str, Any]]:
        signed = case(
            (LedgerEntry.direction == "debit", LedgerEntry.amount_kobo), else_=-LedgerEntry.amount_kobo
        )
        stmt = (
            select(FinancialAccount.code, FinancialAccount.type, func.coalesce(func.sum(signed), 0))
            .join(LedgerEntry, LedgerEntry.account_id == FinancialAccount.id, isouter=True)
            .group_by(FinancialAccount.code, FinancialAccount.type)
            .order_by(FinancialAccount.code)
        )
        if prefix:
            stmt = stmt.where(FinancialAccount.code.like(f"{prefix}%"))
        out = []
        for code, typ, raw in (await session.execute(stmt)).all():
            raw = int(raw or 0)
            out.append({"account": code, "type": typ, "balance_kobo": raw if typ in DEBIT_NORMAL else -raw})
        return out

    async def trial_balance(self, session: AsyncSession) -> dict[str, int]:
        """Both sides in ONE question: between two, somebody pays, and the books would seem not to balance."""

        def side(direction: str) -> ColumnElement[int]:
            amount = case((LedgerEntry.direction == direction, LedgerEntry.amount_kobo), else_=0)
            return func.coalesce(func.sum(amount), 0)

        debit, credit = (await session.execute(select(side("debit"), side("credit")))).one()
        return {"debits_kobo": int(debit), "credits_kobo": int(credit)}

    async def entries_for_order(self, session: AsyncSession, order_id: str) -> list[dict[str, Any]]:
        stmt = (
            select(
                FinancialTransaction.kind,
                FinancialAccount.code,
                LedgerEntry.direction,
                LedgerEntry.amount_kobo,
            )
            .join(LedgerEntry, LedgerEntry.transaction_id == FinancialTransaction.id)
            .join(FinancialAccount, FinancialAccount.id == LedgerEntry.account_id)
            .where(FinancialTransaction.order_id == order_id)
            .order_by(FinancialTransaction.created_at)
        )
        return [
            {"kind": k, "account": a, "direction": d, "amount_kobo": int(amt)}
            for k, a, d, amt in (await session.execute(stmt)).all()
        ]
