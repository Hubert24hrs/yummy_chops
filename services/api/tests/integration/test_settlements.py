"""Shop statements (settlements): a statement never asks Finance to pay more than the shop is owed."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from conftest import PRINCIPALS, auth
from gudmeal_api.ledger import ledger as postings
from gudmeal_api.ledger.tables import RestaurantSettlement

SHOP = "r-jollof-junction"


def iso(moment: datetime) -> str:
    return moment.isoformat()


async def generate(client, start: datetime | None, end: datetime) -> list[dict]:
    period = {"period_end": iso(end)} | ({"period_start": iso(start)} if start else {})
    r = await client.post("/v1/admin/settlements/generate", json=period, headers=auth("finance"))
    assert r.status_code == 201, r.text
    return [row for row in r.json() if row["restaurant_id"] == SHOP]


async def statements(client) -> list[dict]:
    rows = (await client.get("/v1/admin/settlements", headers=auth("finance"))).json()
    return [row for row in rows if row["restaurant_id"] == SHOP]


async def owed(container) -> int:
    async with container.db.session() as s:
        return await container.ledger.balance(s, f"liability:restaurant:{SHOP}")


async def connect_bank(client) -> None:
    business = (
        await client.post("/v1/partner/business", json={"restaurant_id": SHOP}, headers=auth("owner"))
    ).json()
    r = await client.put(
        f"/v1/partner/business/{business['id']}/bank",
        json={"bank_code": "058", "account_number": "0123456789"},
        headers=auth("owner"),
    )
    assert r.status_code == 200, r.text


async def test_a_share_paid_by_split_is_not_paid_again(flow, client, container):
    await connect_bank(client)
    start = datetime.now(UTC) - timedelta(hours=1)
    order = await flow.paid_order()
    share = (await container.repos.orders.get(order["id"])).settlement.restaurant_earning_kobo
    cut = datetime.now(UTC)  # the split is in the first period, the completion in the second
    assert (await flow.deliver(order["id"]))["status"] == "completed"
    assert await owed(container) == 0

    first = await generate(client, start, cut)
    second = await generate(client, cut, datetime.now(UTC))
    assert first[0]["net_kobo"] == -share and second[0]["net_kobo"] == 0
    for row in await statements(client):
        assert row["gross_kobo"] - row["commission_kobo"] + row["adjustments_kobo"] == row["net_kobo"]
        paid = await client.post(
            f"/v1/admin/settlements/{row['id']}/paid",
            json={"bank_reference": "BANK-1"},
            headers=auth("finance"),
        )
        assert paid.status_code == 200
    assert await owed(container) == 0  # nothing was paid out a second time


async def test_statements_are_capped_do_not_overlap_and_payout_checks_the_balance(flow, client, container):
    start = datetime.now(UTC) - timedelta(hours=1)
    order = await flow.paid_order()
    assert (await flow.deliver(order["id"]))["status"] == "completed"
    earned = await owed(container)
    cut = datetime.now(UTC)
    first = await generate(client, start, cut)
    assert first[0]["net_kobo"] == earned > 0
    assert (
        await generate(client, start - timedelta(days=1), cut) == []
    )  # the same days, not on two statements

    # A refund the shop bears arrives after the statement was made: it is owed less than the statement says.
    async with container.db.transaction() as s:
        await container.ledger.post(
            s,
            kind="refund",
            idempotency_key="test:refund",
            postings=postings.refund_issued(
                provider="local_sandbox",
                amount_kobo=10_000,
                stage="after_completion",
                liability="restaurant",
                restaurant_id=SHOP,
            ),
            created_by="test",
        )
    r = await client.post(
        f"/v1/admin/settlements/{first[0]['id']}/paid",
        json={"bank_reference": "BANK-1"},
        headers=auth("finance"),
    )
    assert r.status_code == 422 and "owed less" in r.json()["error"]["message"]

    # The next statement takes off what the unpaid one promises, and so carries the refund.
    again = await flow.paid_order()
    assert (await flow.deliver(again["id"]))["status"] == "completed"
    second = await generate(client, cut, datetime.now(UTC))
    assert second[0]["net_kobo"] == await owed(container) - earned
    r = await client.post(
        f"/v1/admin/settlements/{first[0]['id']}/paid",
        json={"bank_reference": "BANK-1"},
        headers=auth("finance"),
    )
    assert r.status_code == 200  # the shop has now earned the difference

    # Pressed again it is the same answer. Somebody with another transfer in hand is told of the first one.
    for reference, status in (("BANK-1", 200), ("BANK-2", 409)):
        r = await client.post(
            f"/v1/admin/settlements/{first[0]['id']}/paid",
            json={"bank_reference": reference},
            headers=auth("finance"),
        )
        assert r.status_code == status, r.text
    error = r.json()["error"]
    assert "already paid, with the reference BANK-1" in error["message"]
    assert error["details"] == {"reference": "BANK-1"}


async def bears(container, amount_kobo: int, key: str) -> None:
    """The shop bears a refund for an order it was already credited for."""
    async with container.db.transaction() as s:
        await container.ledger.post(
            s,
            kind="refund",
            idempotency_key=key,
            postings=postings.refund_issued(
                provider="local_sandbox",
                amount_kobo=amount_kobo,
                stage="after_completion",
                liability="restaurant",
                restaurant_id=SHOP,
            ),
            created_by="test",
        )


async def sold(flow, container) -> int:
    """One order delivered: what the shop earned with it."""
    before = await owed(container)
    order = await flow.paid_order()
    assert (await flow.deliver(order["id"]))["status"] == "completed"
    return await owed(container) - before


async def pay_out(client, row: dict, reference: str) -> None:
    r = await client.post(
        f"/v1/admin/settlements/{row['id']}/paid",
        json={"bank_reference": reference},
        headers=auth("finance"),
    )
    assert r.status_code == 200, r.text


async def test_what_a_shop_gives_back_before_its_statement_is_made_is_taken_once(flow, client, container):
    """Last week's statement is made on Tuesday, and on Monday the shop had to bear a refund. It was taken off last week's
    statement (the shop was owed less by then), and off this week's again: the difference was on no statement, ever."""
    start = datetime.now(UTC) - timedelta(hours=1)
    last_week = await sold(flow, container)
    cut = datetime.now(UTC)
    await bears(container, 10_000, "test:monday")
    [first] = await generate(client, start, cut)
    assert first["net_kobo"] == last_week - 10_000  # never more than it is owed on the day of the statement
    await pay_out(client, first, "BANK-1")
    assert await owed(container) == 0

    this_week = await sold(flow, container)
    [second] = await generate(client, cut, datetime.now(UTC))
    assert second["net_kobo"] == this_week
    await pay_out(client, second, "BANK-2")
    assert await owed(container) == 0
    for row in await statements(client):
        assert row["gross_kobo"] - row["commission_kobo"] + row["adjustments_kobo"] == row["net_kobo"]


async def test_weeks_out_of_order_and_a_week_that_was_left_out(flow, client, container):
    """The newer week first, and a week that nobody made a statement for: each one's money is on its own statement, and
    what the shop gave back in between is taken once."""
    start = datetime.now(UTC) - timedelta(hours=1)
    one = await sold(flow, container)
    first_cut = datetime.now(UTC)
    two = await sold(flow, container)
    await bears(container, 10_000, "test:second-week")
    second_cut = datetime.now(UTC)
    three = await sold(flow, container)
    end = datetime.now(UTC)
    [third] = await generate(client, second_cut, end)
    assert third["net_kobo"] == three  # the first two weeks have none yet and wait for theirs
    [first] = await generate(client, start, first_cut)
    assert first["net_kobo"] == one
    [second] = await generate(client, first_cut, second_cut)
    assert second["net_kobo"] == two - 10_000
    for n, row in enumerate((third, first, second)):
        await pay_out(client, row, f"BANK-{n}")
    assert await owed(container) == 0


async def test_a_debt_is_taken_from_the_next_earnings_once(flow, client, container):
    """A week in which the shop only gave back: its statement says so, nothing is paid, and the next one takes it off."""
    start = datetime.now(UTC) - timedelta(hours=1)
    await bears(container, 10_000, "test:debt")
    cut = datetime.now(UTC)
    [first] = await generate(client, start, cut)
    assert first["net_kobo"] == -10_000
    earned = await sold(flow, container)
    second_cut = datetime.now(UTC)
    [second] = await generate(client, cut, second_cut)
    assert second["net_kobo"] == earned - 10_000
    await pay_out(client, second, "BANK-1")
    more = await sold(flow, container)
    [third] = await generate(client, second_cut, datetime.now(UTC))
    assert third["net_kobo"] == more == await owed(container)


async def test_a_period_that_is_not_over_gets_no_statement(flow, client, container):
    """The Command Centre offered today as the last day. What a shop sold after the statement was made fell in a period it
    already had a statement for, so it never came on one."""
    order = await flow.paid_order()
    assert (await flow.deliver(order["id"]))["status"] == "completed"
    now = datetime.now(UTC)
    r = await client.post(
        "/v1/admin/settlements/generate",
        json={"period_start": iso(now - timedelta(days=7)), "period_end": iso(now + timedelta(hours=3))},
        headers=auth("finance"),
    )
    assert r.status_code == 422 and "not over yet" in r.json()["error"]["message"]
    assert await statements(client) == []


async def test_finance_sees_which_shop_a_statement_is_for_and_which_account_it_goes_to(
    flow, client, container
):
    """The list had only the shop's internal ID."""
    start = datetime.now(UTC) - timedelta(hours=1)
    order = await flow.paid_order()
    assert (await flow.deliver(order["id"]))["status"] == "completed"
    await generate(client, start, datetime.now(UTC))
    [row] = await statements(client)
    assert row["restaurant_name"] == "Jollof Junction" and row["bank"] is None  # no account yet
    await connect_bank(client)
    [row] = await statements(client)
    assert row["bank"]["account_last4"] == "6789" and row["bank"]["bank_name"] and row["bank"]["account_name"]


async def test_a_payment_that_the_bank_sent_back_is_owed_again(flow, client, container):
    start = datetime.now(UTC) - timedelta(hours=1)
    order = await flow.paid_order()
    assert (await flow.deliver(order["id"]))["status"] == "completed"
    await connect_bank(client)  # after this order, so that Finance pays the shop for it
    earned = await owed(container)
    [statement] = await generate(client, start, datetime.now(UTC))
    url = f"/v1/admin/settlements/{statement['id']}"

    async def paid(reference: str):
        return await client.post(f"{url}/paid", json={"bank_reference": reference}, headers=auth("finance"))

    async def came_back(who: str = "finance"):
        return await client.post(f"{url}/returned", json={"note": "Account closed"}, headers=auth(who))

    r = await came_back()
    assert r.status_code == 409 and "No money was sent" in r.json()["error"]["message"], r.text
    assert (await paid("BANK-1")).status_code == 200 and await owed(container) == 0
    assert (await came_back("ops")).status_code == 403
    for _ in range(2):  # pressed twice: it came back once
        r = await came_back()
        assert (r.status_code, r.json()["status"]) == (200, "pending"), r.text
        assert await owed(container) == earned == statement["net_kobo"]
    [row] = await statements(client)
    assert (row["status"], row["payout_reference"], row["paid_at"]) == ("pending", None, None)
    told = [
        n
        for n in container.notifier.sent
        if n.recipient_uid == PRINCIPALS["owner"].uid and "came back" in n.title
    ]
    assert len(told) == 1 and "Business page" in told[0].body

    # The old transfer is not taken for the new one. The new one counts, and can come back like the first.
    r = await paid("BANK-1")
    assert r.status_code == 409 and "came back from the bank" in r.json()["error"]["message"], r.text
    assert await owed(container) == earned
    assert (await paid("BANK-2")).status_code == 200 and await owed(container) == 0
    assert (await came_back()).status_code == 200 and await owed(container) == earned
    assert (await paid("BANK-2")).status_code == 409
    assert (await paid("BANK-3")).status_code == 200 and await owed(container) == 0
    assert (await paid("BANK-3")).status_code == 200 and await owed(container) == 0

    # In the figures of the period the shop was paid once.
    year = str(datetime.now(UTC).year)
    r = await client.get(
        "/v1/admin/reports/money",
        params={"from": f"{year}-01-01", "to": f"{year}-12-31"},
        headers=auth("finance"),
    )
    report = r.json()
    assert report["paid_out_kobo"] == earned, report
    assert report["received_kobo"] == order["breakdown"]["total_kobo"]
    went = report["refunded_kobo"] + report["provider_fees_kobo"] + report["paid_out_kobo"]
    kept = report["result_kobo"] + report["vat_kobo"] + sum(report["owed_change"].values())
    assert report["received_kobo"] - went == kept


async def test_the_transfer_that_came_back_is_the_one_they_mean(flow, client, container):
    """A colleague wrote down that the first one came back, and paid again. Whoever still had the question about the first
    one open took the second one back, although that money had arrived: the shop would have been paid once more."""
    start = datetime.now(UTC) - timedelta(hours=1)
    order = await flow.paid_order()
    assert (await flow.deliver(order["id"]))["status"] == "completed"
    await connect_bank(client)
    [statement] = await generate(client, start, datetime.now(UTC))
    url = f"/v1/admin/settlements/{statement['id']}"

    async def paid(reference: str) -> None:
        r = await client.post(f"{url}/paid", json={"bank_reference": reference}, headers=auth("finance"))
        assert r.status_code == 200, r.text

    async def came_back(reference: str):
        body = {"note": "Account closed", "bank_reference": reference}
        return await client.post(f"{url}/returned", json=body, headers=auth("finance"))

    await paid("BANK-1")
    for _ in range(2):  # pressed twice
        assert (await came_back("BANK-1")).status_code == 200
    await paid("BANK-2")
    r = await came_back("BANK-1")
    assert r.status_code == 409 and "with the reference BANK-2" in r.json()["error"]["message"], r.text
    [row] = await statements(client)
    assert (row["status"], row["payout_reference"]) == ("paid", "BANK-2") and await owed(container) == 0
    assert (await came_back("BANK-2")).status_code == 200


async def test_statements_start_where_the_last_one_ended(flow, client, container):
    """Finance says only up to which day: no day is left out between two statements, and none is on both."""

    async def sold() -> int:
        order = await flow.paid_order()
        assert (await flow.deliver(order["id"]))["status"] == "completed"
        return (await flow.doc(order["id"])).settlement.restaurant_earning_kobo

    began, earned = datetime.now(UTC), await sold()
    first_end = datetime.now(UTC)
    [first] = await generate(client, None, first_end)
    assert first["net_kobo"] == earned and await generate(client, None, first_end) == []
    earned_later = await sold() + await sold()
    [second] = await generate(client, None, datetime.now(UTC))
    assert (second["net_kobo"], second["orders"]) == (earned_later, 2)
    assert await generate(client, None, datetime.now(UTC)) == []  # nothing since
    rows = sorted(await statements(client), key=lambda row: row["period_end"])
    starts = [datetime.fromisoformat(row["period_start"]) for row in rows]
    # The first one begins with the day of the first sale, in Nigerian time.
    midnight = (began + timedelta(hours=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    assert starts == [midnight - timedelta(hours=1), first_end]
    for row in rows:
        assert row["gross_kobo"] - row["commission_kobo"] + row["adjustments_kobo"] == row["net_kobo"]
    assert sum(row["net_kobo"] for row in rows) == await owed(container)


async def test_a_shop_that_stopped_selling_gets_what_it_is_still_owed(flow, client, container):
    """A refund that the shop bears came after its last statement. It never earns the difference: it is paid the rest."""
    order = await flow.paid_order()
    assert (await flow.deliver(order["id"]))["status"] == "completed"
    [last] = await generate(client, None, datetime.now(UTC))
    earned = last["net_kobo"]
    assert [row["payable_kobo"] for row in await statements(client)] == [earned]
    await bears(container, 10_000, "test:after")
    [row] = await statements(client)
    assert (row["net_kobo"], row["payable_kobo"]) == (earned, earned - 10_000)

    async def paid(**amount):
        body = {"bank_reference": "BANK-1", **amount}
        return await client.post(
            f"/v1/admin/settlements/{row['id']}/paid", json=body, headers=auth("finance")
        )

    for amount in (
        {},
        {"amount_kobo": earned},
        {"amount_kobo": earned + 1},
    ):  # a page that is older than the refund
        r = await paid(**amount)
        assert r.status_code == 422 and await owed(container) == earned - 10_000, r.text
    r = await paid(amount_kobo=earned - 10_000)
    assert r.status_code == 200 and await owed(container) == 0, r.text
    [row] = await statements(client)
    assert (row["status"], row["net_kobo"], row["payable_kobo"]) == ("paid", earned - 10_000, None)
    assert row["gross_kobo"] - row["commission_kobo"] + row["adjustments_kobo"] == row["net_kobo"]
    [after] = await generate(client, None, datetime.now(UTC))  # the refund's own week: it was taken already
    assert after["net_kobo"] == 0


async def test_an_old_statement_that_nobody_paid_stays_on_the_list(client, container):
    """The list has the newest ones, and every one that is still to be paid."""
    monday = datetime(2026, 1, 5, tzinfo=UTC)
    async with container.db.transaction() as s:
        for week in range(205):
            s.add(
                RestaurantSettlement(
                    restaurant_id=SHOP,
                    period_start=monday + timedelta(weeks=week),
                    period_end=monday + timedelta(weeks=week + 1),
                    orders_count=1,
                    gross_kobo=1_000,
                    commission_kobo=0,
                    net_kobo=1_000,
                    status="paid" if week else "pending",
                )
            )
    rows = await statements(client)
    assert len(rows) == 201 and [row["status"] for row in rows[-2:]] == ["paid", "pending"]
    assert rows[-1]["payable_kobo"] == 0  # nothing is owed to this shop
