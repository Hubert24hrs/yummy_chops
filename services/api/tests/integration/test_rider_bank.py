"""Where a rider's withdrawal is paid to (audit of 24 December 2026).

The rider app promised a bank transfer, but nobody asked riders for a bank account: finance saw an amount and a rider
number, with nothing to pay it into."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from conftest import auth, idem
from gudmeal_api.errors import PaymentProviderError
from gudmeal_api.ledger import ledger as postings
from gudmeal_api.ledger.tables import FinancialAccount, FinancialTransaction, LedgerEntry

RIDER = "demo-rider-1"
GTB = {"bank_code": "058", "account_number": "0123456789"}


async def earn(container, amount: int = 1_000_000, *, at: datetime | None = None) -> None:
    """Money the rider has earned, as a completed delivery puts it in the ledger."""
    key = f"test-earned-{amount}-{at}"
    async with container.db.transaction() as s:
        if at is None:
            await container.ledger.post(
                s,
                kind="order_settled",
                idempotency_key=key,
                postings=[
                    postings.Posting("cash:bank", "debit", amount),
                    postings.Posting(postings.rider_account(RIDER), "credit", amount),
                ],
                created_by="test",
            )
            return
        # Posted some time ago (the ledger is append-only, so its rows cannot be given another date afterwards).
        txn = FinancialTransaction(
            kind="order_settled", idempotency_key=key, created_by="test", created_at=at
        )
        s.add(txn)
        await s.flush()
        for code, side in (("cash:bank", "debit"), (postings.rider_account(RIDER), "credit")):
            account = await s.scalar(select(FinancialAccount).where(FinancialAccount.code == code))
            s.add(
                LedgerEntry(
                    transaction_id=txn.id,
                    account_id=account.id,
                    direction=side,
                    amount_kobo=amount,
                    created_at=at,
                )
            )


async def withdraw(client, amount: int):
    return await client.post(
        "/v1/rider/payouts", json={"amount_kobo": amount}, headers={**auth("rider1"), **idem()}
    )


async def test_a_withdrawal_goes_to_the_bank_account_the_rider_gave(client, container):
    await earn(container)
    assert (await client.get("/v1/rider/earnings", headers=auth("rider1"))).json()["bank"] is None
    r = await withdraw(client, 200_000)
    assert r.status_code == 422 and "bank account" in r.json()["error"]["message"], r.text

    banks = (await client.get("/v1/rider/banks", headers=auth("rider1"))).json()
    assert {"code": "058", "name": "Guaranty Trust Bank"} in banks
    r = await client.put("/v1/rider/bank", json=GTB, headers=auth("rider1"))
    assert r.status_code == 200, r.text
    assert r.json()["bank_name"] == "Guaranty Trust Bank" and r.json()["account_last4"] == "6789"
    assert "0123456789" not in r.text
    r = await withdraw(client, 200_000)
    assert r.status_code == 201, r.text
    assert "0123456789" not in (await client.get("/v1/rider/earnings", headers=auth("rider1"))).text

    [row] = (await client.get("/v1/admin/payouts?status=requested", headers=auth("finance"))).json()
    assert (row["bank_name"], row["account_number"]) == ("Guaranty Trust Bank", "0123456789")
    assert row["account_name"] and row["rider_name"] == "Chidi Okafor" and row["rider_phone"]
    assert (await client.get("/v1/admin/payouts", headers=auth("support"))).status_code == 403

    # Changed afterwards: the request already made keeps the account it was made with.
    r = await client.put(
        "/v1/rider/bank", json={"bank_code": "057", "account_number": "9876543210"}, headers=auth("rider1")
    )
    assert r.status_code == 200, r.text
    [row] = (await client.get("/v1/admin/payouts?status=requested", headers=auth("finance"))).json()
    assert row["account_number"] == "0123456789"
    told = [n for n in container.notifier.sent if n.recipient_uid == RIDER and "Bank account" in n.title]
    assert len(told) == 2 and "3210" in told[-1].body and "9876543210" not in told[-1].body


async def test_the_rider_hears_what_became_of_a_withdrawal(client, container):
    await earn(container)
    await client.put("/v1/rider/bank", json=GTB, headers=auth("rider1"))
    paid, refused = (await withdraw(client, 200_000)).json(), (await withdraw(client, 300_000)).json()
    for payout, body in (
        (paid, {"approve": True, "bank_reference": "TRF-0001"}),
        (refused, {"approve": False}),
    ):
        r = await client.post(
            f"/v1/admin/payouts/{payout['id']}/decision", json=body, headers=auth("finance")
        )
        assert r.status_code == 200, r.text
    # Two people had the same list open: the second one is told what the first one did, and with which transfer.
    for payout, done in ((paid, "paid, with the reference TRF-0001"), (refused, "turned down")):
        r = await client.post(
            f"/v1/admin/payouts/{payout['id']}/decision",
            json={"approve": True, "bank_reference": "TRF-0002"},
            headers=auth("admin"),
        )
        assert r.status_code == 422 and f"already {done}" in r.json()["error"]["message"], r.text
    said = [f"{n.title}: {n.body}" for n in container.notifier.sent if n.recipient_uid == RIDER]
    assert any("₦2,000" in x and "6789" in x and "sent" in x for x in said), said
    assert any("₦3,000" in x and "not" in x for x in said), said


async def test_the_bank_says_whose_account_it_is(client, container, monkeypatch):
    class Paystack:
        name = "PAYSTACK"

        async def list_banks(self):
            return [{"code": "058", "name": "Guaranty Trust Bank"}]

        async def resolve_account(self, *, account_number: str, bank_code: str) -> str:
            if account_number.startswith("9"):
                raise PaymentProviderError("Could not resolve account name")
            return "CHIDI OKAFOR"

    monkeypatch.setattr(container.businesses, "paystack", Paystack())
    r = await client.put("/v1/rider/bank", json=GTB, headers=auth("rider1"))
    assert r.status_code == 200 and r.json()["account_name"] == "CHIDI OKAFOR"
    r = await client.put(
        "/v1/rider/bank", json={"bank_code": "058", "account_number": "9999999999"}, headers=auth("rider1")
    )
    assert r.status_code == 422, r.text
    r = await client.put("/v1/rider/bank", json={**GTB, "bank_code": "123"}, headers=auth("rider1"))
    assert r.status_code == 422, r.text
    r = await client.put("/v1/rider/bank", json={**GTB, "account_number": "12345"}, headers=auth("rider1"))
    assert r.status_code == 422, r.text
    kept = (await client.get("/v1/rider/earnings", headers=auth("rider1"))).json()["bank"]
    assert kept["account_last4"] == "6789"  # the refused ones changed nothing
    for path in ("/v1/rider/bank", "/v1/rider/banks"):
        method = client.put if path.endswith("bank") else client.get
        r = await method(path, headers=auth("customer"), **({"json": GTB} if path.endswith("bank") else {}))
        assert r.status_code == 403


async def test_the_last_seven_days_are_the_last_seven_days(client, container):
    """Added up from the first 500 deliveries found, in no particular order: wrong for a busy rider."""
    await earn(container, 100_000)
    await earn(container, 700_000, at=datetime.now(UTC) - timedelta(days=8))
    await earn(container, 250_000, at=datetime.now(UTC) - timedelta(days=6))
    await container.repos.riders.update(RIDER, {"completed_deliveries": 640})
    e = (await client.get("/v1/rider/earnings", headers=auth("rider1"))).json()
    assert e["balance_kobo"] == 1_050_000
    assert e["earned_last_7_days_kobo"] == 350_000
    assert e["deliveries_completed"] == 640
