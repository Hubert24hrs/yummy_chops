"""Database-level money guarantees that only PostgreSQL enforces (run with TEST_DATABASE_URL)."""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL", "").startswith("postgresql"), reason="requires PostgreSQL"
)


async def test_unbalanced_transaction_is_rejected_at_commit(container):
    db = container.db
    txn_id, a1, a2 = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    async with db.transaction() as s:
        await s.execute(
            text(
                "INSERT INTO financial_accounts (id, code, type, currency, is_active, created_at) "
                "VALUES (:a1, 'cash:test', 'asset', 'NGN', true, now()), "
                "(:a2, 'liability:test', 'liability', 'NGN', true, now())"
            ),
            {"a1": a1, "a2": a2},
        )
    with pytest.raises(Exception, match="unbalanced"):
        async with db.transaction() as s:
            await s.execute(
                text(
                    "INSERT INTO financial_transactions (id, kind, idempotency_key, description, created_by, metadata, "
                    "created_at) VALUES (:t, 'test', :k, '', 'test', '{}'::jsonb, now())"
                ),
                {"t": txn_id, "k": txn_id},
            )
            await s.execute(
                text(
                    "INSERT INTO ledger_entries (id, transaction_id, account_id, direction, amount_kobo, currency, "
                    "created_at) VALUES (:e1, :t, :a1, 'debit', 1000, 'NGN', now()), "
                    "(:e2, :t, :a2, 'credit', 999, 'NGN', now())"
                ),
                {"e1": str(uuid.uuid4()), "e2": str(uuid.uuid4()), "t": txn_id, "a1": a1, "a2": a2},
            )
    async with db.session() as s:
        count = (
            await s.execute(text("SELECT count(*) FROM financial_transactions WHERE id = :t"), {"t": txn_id})
        ).scalar()
    assert count == 0  # whole transaction rolled back


async def test_negative_amounts_rejected(container):
    with pytest.raises(Exception, match="ck_entry_positive"):
        async with container.db.transaction() as s:
            await s.execute(
                text(
                    "INSERT INTO ledger_entries (id, transaction_id, account_id, direction, amount_kobo, currency, created_at) "
                    "VALUES ('x', 'y', 'z', 'debit', -5, 'NGN', now())"
                )
            )


async def test_two_withdrawals_at_once_cannot_take_out_more_than_a_rider_is_owed(
    client, container, monkeypatch
):
    """Two requests at the same moment: the row lock on the rider's account lets only one through."""
    import asyncio

    from conftest import auth, idem
    from gudmeal_api.ledger import ledger
    from gudmeal_api.ledger.ledger import LedgerService

    account = ledger.rider_account("demo-rider-1")
    async with container.db.transaction() as s:
        await container.ledger.post(
            s,
            kind="order_settled",
            idempotency_key="race-earned",
            postings=[
                ledger.Posting("cash:bank", "debit", 1_000_000),
                ledger.Posting(account, "credit", 1_000_000),
            ],
            created_by="test",
        )
    original_balance = LedgerService.balance

    async def slow_balance(self, session, code):  # widen the gap between reading the balance and using it
        value = await original_balance(self, session, code)
        if code == account:
            await asyncio.sleep(0.2)
        return value

    monkeypatch.setattr(LedgerService, "balance", slow_balance)
    bank = {"bank_code": "058", "account_number": "0123456789"}
    r = await client.put("/v1/rider/bank", json=bank, headers=auth("rider1"))
    assert r.status_code == 200, r.text
    answers = await asyncio.gather(
        *(
            client.post(
                "/v1/rider/payouts", json={"amount_kobo": 700_000}, headers={**auth("rider1"), **idem()}
            )
            for _ in range(2)
        )
    )
    assert sorted(r.status_code for r in answers) == [201, 422], [r.text for r in answers]
