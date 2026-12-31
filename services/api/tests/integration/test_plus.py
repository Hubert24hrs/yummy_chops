"""Yummy Chops Plus end to end: joining, member prices, renewing early, the reminder before the end, staff view."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from test_chargebacks import bank_takes
from test_money_fixes import FakePaystack, make_older, paystack_event, refund_event, use_paystack
from test_refund_attempts import Bank

from conftest import ADDRESS, auth, idem, join_plus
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


async def test_a_meal_plan_costs_a_member_what_a_member_pays(client):
    body = {"budget_kobo": 3_000_000, "location": ADDRESS["location"], "max_options": 1}

    async def dearest() -> dict:
        r = await client.post("/v1/meal-plans", json=body, headers=auth("customer"))
        assert r.status_code == 200, r.text
        return r.json()["plans"][0]["breakdown"]

    assert (await dearest())["plus_savings_kobo"] == 0
    await join_plus(client)
    price = await dearest()
    assert price["plus_savings_kobo"] > 0 and price["delivery_fee_kobo"] == 0


async def test_join_and_get_member_prices(flow, client, container):
    before = await plus(client)
    assert before["member"] is False and before["membership"] is None
    assert before["plan"]["price_kobo"] == PRICE and before["plan"]["vat_kobo"] == VAT
    assert any("Free delivery" in b for b in before["plan"]["benefits"])
    assert any("points" in b for b in before["plan"]["benefits"])
    await container.repos.store.set("platform_configuration/growth", {"points_enabled": False})
    assert not any("points" in b for b in (await plus(client))["plan"]["benefits"])
    await container.repos.store.delete("platform_configuration/growth")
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


# ---- the money goes back ----------------------------------------------------------------------------------------------


async def payment_of(client, ref: str) -> str:
    """Its number on our team's Payments page."""
    rows = (await client.get("/v1/admin/payments", headers=auth("finance"))).json()
    return next(p["id"] for p in rows if p["reference"] == ref)


async def give_back(client, payment_id: str, who: str = "support", **more) -> dict:
    data = {"reason": "They joined by mistake", **more}
    r = await client.post(f"/v1/admin/payments/{payment_id}/refund", json=data, headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def agree(client, refund_id: str, **more) -> dict:
    url = f"/v1/admin/refunds/{refund_id}/decision"
    r = await client.post(url, json={"approve": True, **more}, headers=auth("finance"))
    assert r.status_code == 200, r.text
    return r.json()


async def test_our_team_gives_the_money_for_plus_back(flow, client, container):
    """There is no order, and so no order's page to do it on. Two people look at it, as with every refund."""
    payment_id = await payment_of(client, await join_plus(client))
    asked = await give_back(client, payment_id)
    assert (asked["status"], asked["amount_kobo"], asked["order_id"]) == ("requested", PRICE, None)
    assert (await give_back(client, payment_id))["id"] == asked["id"]  # pressed twice
    assert (await plus(client))["member"] is True  # until the money is back
    assert (await agree(client, asked["id"]))["status"] == "succeeded"
    accounts = await ledger(client)
    assert [accounts.get(a, 0) for a in ("cash:sandbox", "revenue:plus", "liability:vat")] == [0, 0, 0]
    now = await plus(client)
    assert now["member"] is False and now["membership"]["status"] == "expired"
    assert (await flow.quote())["breakdown"]["plus_savings_kobo"] == 0
    told = await container.repos.notifications.find(where=[("recipient_uid", "==", "cust-1")], limit=100)
    said = {n.title: n.body for n in told}
    assert said["Refund paid"].startswith("₦1,500 for Yummy Chops Plus went back to")
    assert "Yummy Chops Plus has ended" in said

    again = {"reason": "And once more, please"}
    r = await client.post(f"/v1/admin/payments/{payment_id}/refund", json=again, headers=auth("support"))
    assert r.status_code == 422 and "Nothing is left of this payment" in r.json()["error"]["message"]
    await join_plus(client)  # they changed their mind
    assert (await plus(client))["member"] is True
    order = await flow.paid_order()
    of_order = await payment_of(client, (await flow.doc(order["id"])).payment.reference)
    r = await client.post(f"/v1/admin/payments/{of_order}/refund", json=again, headers=auth("finance"))
    assert r.status_code == 422 and "on the order's page" in r.json()["error"]["message"]


async def test_a_part_of_the_money_does_not_end_plus(client):
    payment_id = await payment_of(client, await join_plus(client))
    part = await give_back(client, payment_id, amount_kobo=50_000)
    await agree(client, part["id"])
    assert (await plus(client))["member"] is True
    rest = await give_back(client, payment_id)
    assert rest["amount_kobo"] == PRICE - 50_000
    await agree(client, rest["id"])
    assert (await plus(client))["member"] is False
    assert (await ledger(client)).get("revenue:plus", 0) == 0


async def test_the_next_period_stays_when_the_first_is_given_back(client, container):
    first = await payment_of(client, await join_plus(client))
    now = datetime.now(UTC)
    # Five days are left of the first one, and they renew it.
    period = f"memberships/cust-1/periods/{first}"
    was = {"starts_at": now - timedelta(days=25), "ends_at": now + timedelta(days=5)}
    await container.repos.store.update(period, was)
    await container.repos.memberships.update("cust-1", {"paid_through": was["ends_at"]})
    await join_plus(client)
    await agree(client, (await give_back(client, first))["id"])
    left = await plus(client)
    until = datetime.fromisoformat(left["membership"]["paid_through"])
    assert left["member"] is True and abs(until - now - timedelta(days=30)) < timedelta(minutes=1)
    assert "Your Yummy Chops Plus ends earlier" in await notes(container, "cust-1")


async def test_plus_given_back_on_the_providers_own_pages(client, container):
    """The alert says where to put it on the books, and nothing is sent a second time."""
    use_paystack(container, fake := Bank())
    container.payments.default_provider = "paystack"
    ref = (await subscribe(client)).json()["payment"]["reference"]
    await paystack_event(client, "charge.success", {"id": 4099, "reference": ref})
    assert (await plus(client))["member"] is True
    there = {"id": 900, "amount": PRICE, "transaction": fake.number(ref), "transaction_reference": ref}
    fake.made.append({**there, "status": "processed", "createdAt": datetime.now(UTC).isoformat()})
    await paystack_event(client, "refund.processed", refund_event(ref, PRICE, "processed"))
    [alert] = (await client.get("/v1/admin/alerts", headers=auth("finance"))).json()["items"]
    assert "It paid for Yummy Chops Plus" in alert["text"] and "on the Payments page" in alert["text"]
    asked = await give_back(client, await payment_of(client, ref), reason="Given back on Paystack's page")
    sent = await agree(client, asked["id"], provider_refund_id="900")
    assert (sent["status"], sent["provider_refund_id"]) == ("succeeded", "900")
    assert len(fake.made) == 1  # nothing was sent
    assert (await ledger(client))["cash:paystack"] == 0
    assert (await plus(client))["member"] is False


async def test_plus_ends_when_the_bank_takes_the_money_back(client, container):
    use_paystack(container, FakePaystack())
    container.payments.default_provider = "paystack"
    ref = (await subscribe(client)).json()["payment"]["reference"]
    await paystack_event(client, "charge.success", {"id": 4099, "reference": ref})
    await bank_takes(client, ref, PRICE)
    assert (await plus(client))["member"] is False
    told = await notes(container, "cust-1")
    assert "Yummy Chops Plus has ended" in told and "Refund paid" not in told


async def test_money_that_is_back_already_starts_no_plus(client, container, pubsub):
    """The news that it was paid comes last."""
    ref = await paid_page(client)
    await agree(client, (await give_back(client, await payment_of(client, ref)))["id"])
    await pubsub.deliver("refund.succeeded")
    assert await pubsub.deliver("plus.paid") == 1
    assert (await plus(client))["member"] is False
    assert "Welcome to Yummy Chops Plus" not in await notes(container, "cust-1")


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
