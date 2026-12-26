"""Yummy Chops Plus end to end: joining, member prices, renewing early, the reminder before the end, staff view."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from test_money_fixes import make_older

from conftest import auth, idem, join_plus
from gudmeal_api.ledger.tables import PaymentRecord

PRICE = 150_000  # ₦1,500 per 30 days, VAT included
VAT = 10_465


async def ledger(client) -> dict[str, int]:
    data = (await client.get("/v1/admin/ledger", headers=auth("finance"))).json()
    assert data["trial_balance"]["debits_kobo"] == data["trial_balance"]["credits_kobo"]
    return {a["account"]: a["balance_kobo"] for a in data["accounts"]}


async def plus(client, who: str = "customer") -> dict:
    r = await client.get("/v1/plus", headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def notes(container, uid: str) -> list[str]:
    found = await container.repos.notifications.find(where=[("recipient_uid", "==", uid)], limit=100)
    return [n.title for n in found]


async def test_join_and_get_member_prices(flow, client, container):
    before = await plus(client)
    assert before["member"] is False and before["membership"] is None
    assert before["plan"]["price_kobo"] == PRICE and before["plan"]["vat_kobo"] == VAT
    assert any("Free delivery" in b for b in before["plan"]["benefits"])
    normal = await flow.quote()

    key = idem()
    started, again = [
        (await client.post("/v1/plus/subscribe", json={}, headers={**auth("customer"), **key})).json()
        for _ in range(2)  # asked twice (a double tap): one payment
    ]
    assert started["payment"]["reference"] == again["payment"]["reference"]
    assert started["payment"]["authorization_url"] and started["member"] is False  # it starts once it is paid
    ref = started["payment"]["reference"]
    for _ in range(2):  # the provider's message may come twice
        await client.post(f"/v1/dev/sandbox-checkout/{ref}/complete?outcome=success")
    joined = await plus(client)
    assert joined["member"] is True and joined["membership"]["periods"] == 1
    assert joined["membership"]["days_left"] in (29, 30) and joined["membership"]["auto_renew"] is False
    accounts = await ledger(client)
    assert accounts["revenue:plus"] == PRICE - VAT and accounts["liability:vat"] >= VAT
    assert "Welcome to Yummy Chops Plus" in await notes(container, "cust-1")

    member = await flow.quote()
    b, n = member["breakdown"], normal["breakdown"]
    assert b["delivery_fee_kobo"] == 0 and n["delivery_fee_kobo"] > 0
    assert b["service_fee_kobo"] < n["service_fee_kobo"]
    assert b["plus_savings_kobo"] == n["total_kobo"] - b["total_kobo"] > 0
    assert (await flow.quote("customer2"))["breakdown"]["plus_savings_kobo"] == 0  # not a member

    order = await flow.paid_order()  # creating the order re-prices with the same benefits
    assert order["breakdown"]["plus_savings_kobo"] == b["plus_savings_kobo"]

    config = (await client.get("/v1/config/public")).json()["plus"]
    assert config["price_kobo"] == PRICE and config["free_delivery_min_subtotal_kobo"] == 300_000


async def test_renewing_in_the_last_week_adds_to_the_end(client, container):
    await join_plus(client)
    now = await plus(client)
    first_end = datetime.fromisoformat(now["membership"]["paid_through"])
    assert first_end > datetime.now(UTC) + timedelta(days=29)
    assert now["membership"]["can_renew"] is False  # one paid period ahead at most
    r = await client.post("/v1/plus/subscribe", json={}, headers={**auth("customer"), **idem()})
    assert r.status_code == 422 and "already a Yummy Chops Plus member" in r.json()["error"]["message"]

    five_days = datetime.now(UTC) + timedelta(days=5)
    await container.repos.memberships.update("cust-1", {"paid_through": five_days})
    assert (await plus(client))["membership"]["can_renew"] is True
    await join_plus(client)
    later = await plus(client)
    assert later["membership"]["periods"] == 2
    assert datetime.fromisoformat(later["membership"]["paid_through"]) == five_days + timedelta(days=30)
    assert "Yummy Chops Plus renewed" in await notes(container, "cust-1")


async def subscribe(client):
    return await client.post("/v1/plus/subscribe", json={}, headers={**auth("customer"), **idem()})


async def paid_page(client) -> str:
    """They paid, and the payment page sends them back."""
    ref = (await subscribe(client)).json()["payment"]["reference"]
    r = await client.post(f"/v1/dev/sandbox-checkout/{ref}/complete?outcome=success")
    assert r.status_code == 303, r.text
    return ref


async def test_nobody_pays_twice_while_the_news_of_a_payment_is_on_its_way(client, container, pubsub):
    """Online the news of a payment is handled a moment later, and until then the page still offers "Join"."""
    first, again = [(await subscribe(client)).json()["payment"]["reference"] for _ in range(2)]
    assert first == again  # the page that is open, not a second one that could be paid as well
    await make_older(container, PaymentRecord, "created_at", timedelta(minutes=26))
    assert await paid_page(client) != first
    assert (await plus(client))["member"] is False
    r = await subscribe(client)
    assert r.status_code == 422 and "already a Yummy Chops Plus member" in r.json()["error"]["message"]
    assert await pubsub.deliver("plus.paid") == 1
    now = await plus(client)
    assert now["member"] is True and now["membership"]["periods"] == 1
    assert (await notes(container, "cust-1")).count("Welcome to Yummy Chops Plus") == 1
    assert (await ledger(client))["revenue:plus"] == PRICE - VAT


async def test_the_membership_is_there_when_they_come_back(client, container, pubsub):
    ref = await paid_page(client)
    r = await client.post("/v1/payments/verify", json={"reference": ref}, headers=auth("customer"))
    assert r.status_code == 200 and r.json()["status"] == "succeeded", r.text
    assert (await plus(client))["member"] is True
    await pubsub.deliver()
    assert (await plus(client))["membership"]["periods"] == 1


async def test_members_are_told_once_before_it_ends_and_never_charged_by_themselves(client, container):
    await join_plus(client)
    assert (await client.post("/internal/jobs/renew-plus")).status_code == 403  # Cloud Scheduler only
    job = {"url": "/internal/jobs/renew-plus", "headers": {"X-Internal-Token": "test-internal-secret"}}
    assert (await client.post(**job)).json() == {"reminded": 0}  # a month to go

    soon = datetime.now(UTC) + timedelta(days=2)
    await container.repos.memberships.update("cust-1", {"paid_through": soon})
    assert (await client.post(**job)).json() == {"reminded": 1}
    assert (await client.post(**job)).json() == {"reminded": 0}  # however often the job runs
    note = (await client.get("/v1/me/notifications", headers=auth("customer"))).json()[0]
    assert note["title"] == "Keep Yummy Chops Plus" and note["body"].startswith("Renew it in the app")

    # Renewed: the next period gets its own reminder when it ends.
    await join_plus(client)
    assert (await client.post(**job)).json() == {"reminded": 0}
    await container.repos.memberships.update(
        "cust-1", {"paid_through": datetime.now(UTC) + timedelta(hours=30)}
    )
    assert (await client.post(**job)).json() == {"reminded": 1}

    # Not renewed: the benefits stop, and nothing is charged.
    await container.repos.memberships.update(
        "cust-1", {"paid_through": datetime.now(UTC) - timedelta(days=3)}
    )
    assert (await client.post(**job)).json() == {"reminded": 0}
    ended = await plus(client)
    assert ended["member"] is False and ended["membership"]["status"] == "expired"
    assert (await ledger(client))["revenue:plus"] == 2 * (PRICE - VAT)


async def test_staff_view(client):
    await join_plus(client, "customer2")
    assert (await client.get("/v1/admin/growth", headers=auth("customer"))).status_code == 403
    stats = (await client.get("/v1/admin/growth", headers=auth("finance"))).json()["plus"]
    assert stats["active_members"] == 1 and stats["ending_in_7_days"] == 0
    assert stats["revenue_kobo"] == PRICE - VAT
