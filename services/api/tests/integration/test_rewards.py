"""Yummy points and referrals end to end: earning, Plus double points, redeeming, refunds, referral rewards."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from test_group_orders import JOLLOF, add
from test_group_orders import create as group
from test_services_and_parcels import PICKUP, paid_parcel

from conftest import ADDRESS, PRINCIPALS, auth, idem, join_plus


async def rewards(client, who: str = "customer") -> dict:
    r = await client.get("/v1/rewards", headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def quote_with(
    client, voucher: str | None, who: str = "customer", number: str | None = None, **changes
):
    body = {
        "restaurant_id": "r-jollof-junction",
        "lines": [
            {
                "item_id": "jj-party-jollof",
                "quantity": 2,
                "selections": [{"group_id": "r-jollof-junction-protein", "choice_ids": ["chicken"]}],
            }
        ],
        "fulfillment": "delivery",
        "delivery_address": {**ADDRESS, "contact_phone": number or ADDRESS["contact_phone"]},
        "voucher_code": voucher,
    }
    return await client.post("/v1/quotes", json=body | changes, headers=auth(who))


async def ledger(client) -> dict[str, int]:
    data = (await client.get("/v1/admin/ledger", headers=auth("finance"))).json()
    assert data["trial_balance"]["debits_kobo"] == data["trial_balance"]["credits_kobo"]
    return {a["account"]: a["balance_kobo"] for a in data["accounts"]}


async def test_points_on_completed_orders_double_for_plus_and_redeeming(flow, client, container):
    start = await rewards(client)
    assert start["points"] == 0 and start["referral"]["code"].startswith("ADAO")
    assert (await rewards(client))["referral"]["code"] == start["referral"]["code"]  # stable

    order = await flow.paid_order()
    assert (await rewards(client))["points"] == 0  # points come when the order is completed
    done = await flow.deliver(order["id"])
    assert done["status"] == "completed"
    earned = done["breakdown"]["total_kobo"] // 10_000
    now = await rewards(client)
    assert now["points"] == earned == now["lifetime_points"]
    assert now["history"][0]["kind"] == "earned" and now["history"][0]["order_id"] == order["id"]
    assert (now["history"][0]["order_code"], now["history"][0]["shop"]) == (
        order["short_code"],
        "Jollof Junction",
    )
    await container.handlers.dispatch("order.completed", {"order_id": order["id"]})  # replayed event
    assert (await rewards(client))["points"] == earned

    # Plus members earn double.
    await join_plus(client)
    second = await flow.deliver((await flow.paid_order())["id"])
    double = 2 * (second["breakdown"]["total_kobo"] // 10_000)
    after = await rewards(client)
    assert after["points"] == earned + double and after["earn"]["member"] is True

    # Redeem in steps of 500 points for a personal ₦500 voucher.
    r = await client.post("/v1/rewards/redeem", json={"points": 300}, headers={**auth("customer"), **idem()})
    assert r.status_code == 422 and "steps of 500" in r.json()["error"]["message"]
    if after["points"] < 500:
        await container.rewards.earn("cust-1", "bonus-for-test", 5_000_000)  # top up points for the test
    balance = (await rewards(client))["points"]
    key = idem()["Idempotency-Key"]
    r = await client.post(
        "/v1/rewards/redeem", json={"points": 500}, headers={**auth("customer"), "Idempotency-Key": key}
    )
    assert r.status_code == 201, r.text
    again = await client.post(
        "/v1/rewards/redeem", json={"points": 500}, headers={**auth("customer"), "Idempotency-Key": key}
    )
    voucher = r.json()["voucher"]
    assert again.json()["voucher"]["code"] == voucher["code"]  # replay: redeemed once
    # A server that stopped before it could keep its answer does it again: also then it is one voucher.
    once_more = await container.rewards.redeem(PRINCIPALS["customer"], 500, key)
    assert (once_more["voucher"]["code"], once_more["points"]) == (voucher["code"], balance - 500)
    assert voucher["value_kobo"] == 50_000 and voucher["min_subtotal_kobo"] == 200_000
    assert (await rewards(client))["points"] == balance - 500
    r = await client.post(
        "/v1/rewards/redeem", json={"points": 1_000_000}, headers={**auth("customer"), **idem()}
    )
    assert r.status_code == 422 and "enough Yummy points" in r.json()["error"]["message"]

    # The voucher is personal: it works in my quote, and nobody else's.
    mine = (await client.get("/v1/rewards/vouchers", headers=auth("customer"))).json()
    assert [v["code"] for v in mine] == [voucher["code"]]
    assert (await quote_with(client, voucher["code"], "customer2")).status_code == 422
    q = await quote_with(client, voucher["code"])
    assert q.status_code == 201 and q.json()["breakdown"]["discount_kobo"] == 50_000
    promotions_before = (await ledger(client)).get("expense:promotions", 0)
    used = await flow.deliver((await flow.paid_order(voucher=voucher["code"]))["id"])
    assert used["breakdown"]["discount_kobo"] == 50_000
    assert (await ledger(client))["expense:promotions"] == promotions_before + 50_000  # platform-funded
    assert (await client.get("/v1/rewards/vouchers", headers=auth("customer"))).json() == []


async def test_refunds_after_completion_take_points_back(flow, client, container):
    done = await flow.deliver((await flow.paid_order())["id"])
    earned = done["breakdown"]["total_kobo"] // 10_000
    item = done["lines"][1]
    r = await client.post(
        "/v1/support/tickets",
        headers=auth("customer"),
        json={
            "order_id": done["id"],
            "category": "missing_item",
            "description": "The drinks were missing",
            "missing_item_ids": [item["item_id"]],
        },
    )
    ticket = r.json()
    r = await client.patch(
        f"/v1/admin/support/tickets/{ticket['id']}",
        headers=auth("support"),
        json={
            "status": "resolved",
            "resolution": "Refunding missing drinks",
            "refund_amount_kobo": item["line_total_kobo"],
            "refund_liability": "restaurant",
        },
    )
    assert r.status_code == 200, r.text
    refund = (await client.get("/v1/admin/refunds?status=requested", headers=auth("finance"))).json()[0]
    r = await client.post(
        f"/v1/admin/refunds/{refund['id']}/decision", json={"approve": True}, headers=auth("finance")
    )
    assert r.status_code == 200, r.text
    assert (await flow.get(done["id"]))["status"] == "partially_refunded"
    taken = earned * item["line_total_kobo"] // done["breakdown"]["total_kobo"]
    now = await rewards(client)
    assert now["points"] == earned - taken and now["lifetime_points"] == earned
    assert now["history"][0]["kind"] == "reversed" and now["history"][0]["points"] == -taken
    await container.handlers.dispatch("order.partially_refunded", {"order_id": done["id"]})  # replay
    assert (await rewards(client))["points"] == earned - taken


async def test_referrals(flow, client, container):
    code = (await rewards(client))["referral"]["code"]  # Ada invites Bayo
    for bad, message in ((code, "your own"), ("NOPE1234", "don't recognise"), ("!!!!", "doesn't look like")):
        who = "customer" if bad == code else "customer2"
        r = await client.post("/v1/rewards/referral", json={"code": bad}, headers=auth(who))
        assert r.status_code == 422 and message in r.json()["error"]["message"], r.text

    r = await client.post("/v1/rewards/referral", json={"code": code.lower()}, headers=auth("customer2"))
    assert r.status_code == 200, r.text
    gift = r.json()["voucher"]
    assert gift["value_kobo"] == 100_000 and gift["min_subtotal_kobo"] == 300_000
    r = await client.post("/v1/rewards/referral", json={"code": code}, headers=auth("customer2"))
    assert r.status_code == 422 and "already used" in r.json()["error"]["message"]
    bayo = await rewards(client, "customer2")
    assert bayo["referral"]["applied"] is True and bayo["referral"]["can_apply"] is False
    assert "for up to 10 friends a month" in (await rewards(client))["referral"]["terms"]
    assert await about(container, "Someone used your referral code") == [
        "You'll get ₦1,000 off when they complete their first order. You can have this for up to 10 friends a month."
    ]

    # Bayo's first completed order (with the gift) rewards Ada once.
    order = await flow.paid_order("customer2", voucher=gift["code"])
    assert order["breakdown"]["discount_kobo"] == 100_000
    assert (await rewards(client))["vouchers"] == []
    await flow.deliver(order["id"], "customer2")
    ada = await rewards(client)
    assert ada["referral"]["friends_rewarded"] == 1
    assert [v["source"] for v in ada["vouchers"]] == ["referrer"]
    await flow.deliver((await flow.paid_order("customer2"))["id"], "customer2")  # second order: no reward
    assert len((await rewards(client))["vouchers"]) == 1

    # A customer who has already ordered can't use a code.
    chika = await rewards(client, "customer3")
    await flow.paid_order("customer3")
    r = await client.post("/v1/rewards/referral", json={"code": code}, headers=auth("customer3"))
    assert r.status_code == 422 and "new customers" in r.json()["error"]["message"]
    assert chika["referral"]["can_apply"] is True


async def test_an_invitation_that_is_typed_as_a_voucher(client):
    """New customers look for a place for their friend's code, and checkout has one that says "Voucher"."""
    ada = (await rewards(client))["referral"]
    assert ada["share_text"] == (
        "Get ₦1,000 off your first Yummy Chops order of ₦3,000 or more: order on http://localhost:3000 and enter my code "
        f"{ada['code']} at checkout."
    )
    r = await quote_with(client, f" {ada['code'].lower()} ", "customer2")
    assert "friend's invitation" in why_not(r) and r.json()["error"]["details"] == {"invitation": ada["code"]}
    r = await quote_with(client, "ADAO0000", "customer2")
    assert why_not(r) == "Voucher code not recognised"


async def test_why_a_voucher_does_not_work_on_a_small_order(client):
    drink = [{"item_id": "r-jollof-junction-drink-0", "quantity": 1}]
    r = await quote_with(client, "WELCOME500", lines=drink)
    assert why_not(r) == (
        "This voucher works on orders of ₦3,000 or more, before delivery and fees. Yours is ₦2,500."
    )


async def about(container, title: str) -> list[str]:
    """What the notices with this title said to the one who invited."""
    notes = await container.repos.notifications.find(where=[("recipient_uid", "==", "cust-1")], limit=50)
    return [n.body for n in notes if n.title == title]


async def test_monthly_cap_settings_and_staff_view(flow, client, container):
    cfg = (await client.get("/v1/admin/config/growth", headers=auth("admin"))).json()
    assert (
        await client.put("/v1/admin/config/growth", json=cfg, headers=auth("customer"))
    ).status_code == 403
    r = await client.put(
        "/v1/admin/config/growth", json={**cfg, "referrer_monthly_cap": 1}, headers=auth("admin")
    )
    assert r.status_code == 200 and r.json()["version"] == cfg["version"] + 1
    # A page opened before that change would undo it: it has to be reloaded first.
    stale = await client.put("/v1/admin/config/growth", json=cfg, headers=auth("admin"))
    assert stale.status_code == 409 and "Reload" in stale.json()["error"]["message"]
    code = (await rewards(client))["referral"]["code"]
    for who in ("customer2", "customer3"):
        assert (
            await client.post("/v1/rewards/referral", json={"code": code}, headers=auth(who))
        ).status_code == 200
        await flow.deliver((await flow.paid_order(who))["id"], who)
    ada = await rewards(client)
    assert ada["referral"]["friends_rewarded"] == 2 and len(ada["vouchers"]) == 1  # capped at 1 a month
    account = await container.repos.rewards.get("cust-1")
    assert account.month_key == datetime.now(UTC).strftime("%Y-%m") and account.month_rewards == 1
    # They were told of both friends that they count, so they hear about both what came of it.
    told = await about(container, "Your friend's first order is done")
    assert sorted(body[:30] for body in told) == [
        "Here's ₦1,000 off your next or",
        "You've had your reward for 1 f",
    ]
    assert "none for this one" in " ".join(told)

    assert (await client.get("/v1/admin/growth", headers=auth("customer"))).status_code == 403
    stats = (await client.get("/v1/admin/growth", headers=auth("finance"))).json()["rewards"]
    assert stats["referred_customers"] == 2 and stats["referrals_rewarded"] == 2
    assert stats["vouchers"]["referral"]["issued"] == 2 and stats["vouchers"]["referrer"]["issued"] == 1
    assert stats["points_outstanding"] > 0
    audit = (await client.get("/v1/admin/audit?resource_type=config", headers=auth("admin"))).json()
    assert audit[0]["action"] == "growth_config.saved"


# ---- whoever signs out is a new guest, and no new customer -------------------------------------------------------------
ADAS = "0801 111 1111"  # Ada's number, written another way
NEW = "+2348055550000"


async def place(client, quote_id: str, who: str, number: str | None):
    body = {"quote_id": quote_id, "channel": "web", "contact_phone": number}
    return await client.post("/v1/orders", json=body, headers={**auth(who), **idem()})


async def invited_by_chika(client, who: str) -> str:
    """They enter Chika's invitation: the code of their gift."""
    code = (await rewards(client, "customer3"))["referral"]["code"]
    r = await client.post("/v1/rewards/referral", json={"code": code}, headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()["voucher"]["code"]


def why_not(r) -> str:
    assert r.status_code == 422 and r.json()["error"]["code"] == "voucher_invalid", r.text
    return r.json()["error"]["message"]


async def test_an_invitation_is_for_somebody_who_never_ordered_with_this_number(flow, client):
    await flow.paid_order()  # Ada orders, signs out, and is a new guest: the second account
    gift = await invited_by_chika(client, "customer2")
    # The price doesn't say so: with a gift and a number, anybody could ask there who orders here.
    quote = await quote_with(client, gift, "customer2")
    assert quote.status_code == 201, quote.text
    assert "somebody has ordered with this phone number" in why_not(
        await place(client, quote.json()["id"], "customer2", None)
    )

    quote = await quote_with(client, gift, "customer2", NEW)
    assert quote.status_code == 201 and quote.json()["breakdown"]["discount_kobo"] == 100_000
    quote_id = quote.json()["id"]
    assert "new customers" in why_not(
        await place(client, quote_id, "customer2", ADAS)
    )  # the number at the door counts
    r = await place(client, quote_id, "customer2", NEW)
    assert r.status_code == 201, r.text

    # One that is collected needs no number, except with a voucher that is for one person once.
    pickup = {"fulfillment": "pickup", "delivery_address": None}
    await client.post(f"/v1/orders/{r.json()['id']}/cancel", json={}, headers=auth("customer2"))
    quote_id = (await quote_with(client, gift, "customer2", **pickup)).json()["id"]
    assert "Add your phone number" in why_not(await place(client, quote_id, "customer2", None))
    assert "new customers" in why_not(await place(client, quote_id, "customer2", ADAS))
    assert (await place(client, quote_id, "customer2", NEW)).status_code == 201


async def test_two_gifts_do_not_go_on_two_unpaid_orders_with_one_number(flow, client):
    first, second = await invited_by_chika(client, "customer"), await invited_by_chika(client, "customer2")
    plain = await quote_with(client, None, "customer", NEW)
    assert (await place(client, plain.json()["id"], "customer", NEW)).status_code == 201
    # An order that nobody has paid yet makes nobody a customer.
    quote = await quote_with(client, second, "customer2", NEW)
    assert quote.status_code == 201, quote.text

    held = await quote_with(client, first, "customer", NEW)
    order = await place(client, held.json()["id"], "customer", NEW)
    assert order.status_code == 201, order.text
    assert "new customers" in why_not(await place(client, quote.json()["id"], "customer2", NEW))
    await client.post(f"/v1/orders/{order.json()['id']}/cancel", json={}, headers=auth("customer"))
    assert (await place(client, quote.json()["id"], "customer2", NEW)).status_code == 201


async def test_nobody_is_rewarded_for_inviting_themselves_or_an_old_customer(flow, client, container):
    await flow.paid_order()
    await invited_by_chika(client, "customer2")  # Ada again: this order has her number too
    order = await flow.paid_order("customer2")
    await flow.deliver(order["id"], "customer2")
    chika = await rewards(client, "customer3")
    assert chika["vouchers"] == [] and chika["referral"]["friends_rewarded"] == 0
    assert flow.told("customer3")[-1] == "Your invitation brought no gift"
    await container.handlers.dispatch("order.completed", {"order_id": order["id"]})  # told twice
    assert flow.told("customer3").count("Your invitation brought no gift") == 1


async def test_a_new_customer_stays_new_when_somebody_at_home_orders_after_them(flow, client):
    await invited_by_chika(client, "customer2")
    order = await flow.paid_order("customer2")
    await flow.paid_order()  # with the same number, before the first one has arrived
    await flow.deliver(order["id"], "customer2")
    chika = await rewards(client, "customer3")
    assert [v["source"] for v in chika["vouchers"]] == ["referrer"]


async def test_whoever_has_a_known_number_on_the_account_can_enter_no_invitation(flow, client):
    quote = await quote_with(client, None, "customer2", "08044444444")
    order = (await place(client, quote.json()["id"], "customer2", None)).json()
    ref = (
        await client.post(
            f"/v1/orders/{order['id']}/checkout", json={}, headers={**auth("customer2"), **idem()}
        )
    ).json()["reference"]
    await client.post(f"/v1/dev/sandbox-checkout/{ref}/complete?outcome=success")
    code = (await rewards(client))["referral"]["code"]
    r = await client.post("/v1/rewards/referral", json={"code": code}, headers=auth("customer3"))
    assert r.status_code == 422 and "new customers" in r.json()["error"]["message"]
    # A guest gave the number with the address only: our team finds the order by it all the same.
    assert (await flow.doc(order["id"])).customer_phone == "08044444444"


@pytest.mark.parametrize("typed", ["0803 123 4567", "+234 803 123 4567"])
async def test_a_number_that_was_typed_with_spaces_is_the_same_number(flow, client, typed):
    """The pages send the sender's number of a package as it was typed, and the order kept it like that."""
    await paid_parcel(client, "customer2", pickup={**PICKUP, "phone": typed})
    quote = await quote_with(client, None, "customer3", NEW)
    r = await place(client, quote.json()["id"], "customer3", typed)
    assert (await flow.doc(r.json()["id"])).customer_phone == typed.replace(" ", "")
    gift = await invited_by_chika(client, "customer")
    quote = await quote_with(client, gift, "customer", "+2348031234567")
    assert "new customers" in why_not(await place(client, quote.json()["id"], "customer", None))


async def test_a_group_that_collects_its_order_with_an_app_that_asks_for_no_number(client, container):
    """The apps did not ask the host for one before the server wanted it: one that we know is enough."""
    voucher = {"code": "HELLO", "kind": "fixed", "value": 50_000}
    await client.put("/v1/admin/vouchers/HELLO", json=voucher, headers=auth("admin"))
    g = await group(client, "customer2", fulfillment="pickup", delivery_address=None)
    await add(client, g["id"], "customer2", {**JOLLOF, "quantity": 2})

    async def checkout():
        url, body = f"/v1/group-orders/{g['id']}/checkout", {"voucher_code": "HELLO"}
        return await client.post(url, json=body, headers={**auth("customer2"), **idem()})

    assert "Add your phone number" in why_not(await checkout())
    r = await client.post(
        "/v1/me/addresses", json={**ADDRESS, "contact_phone": NEW}, headers=auth("customer2")
    )
    assert r.is_success, r.text
    r = await checkout()
    assert r.status_code == 201, r.text
    assert (await container.repos.orders.get(r.json()["order"]["id"])).customer_phone == NEW


async def test_a_delivery_needs_a_number_of_its_own(client):
    """One from another saved address would do for a group that collects its order. Here the rider would call their mother."""
    mum = {**ADDRESS, "label": "Mum", "contact_phone": NEW}
    assert (await client.post("/v1/me/addresses", json=mum, headers=auth("customer2"))).is_success
    office = {k: v for k, v in ADDRESS.items() if k != "contact_phone"} | {"line1": "1 Admiralty Way"}
    quote = await quote_with(client, None, "customer2", delivery_address=office)
    r = await place(client, quote.json()["id"], "customer2", None)
    assert r.status_code == 422 and r.json()["error"]["details"]["field"] == "contact_phone", r.text


@pytest.mark.parametrize("times", [1, 2])
async def test_a_promo_code_counts_for_the_person_and_not_for_the_account(flow, client, times):
    voucher = {"code": "HELLO", "kind": "fixed", "value": 50_000, "per_customer_limit": times}
    r = await client.put("/v1/admin/vouchers/HELLO", json=voucher, headers=auth("admin"))
    assert r.status_code == 200, r.text
    held = [await flow.paid_order(voucher="HELLO")]
    if times == 2:
        held.append(await flow.paid_order("customer2", voucher="HELLO"))  # the same number, one is still left
    quote_id = (await quote_with(client, "HELLO", "customer2")).json()["id"]
    assert "used with this phone number" in why_not(await place(client, quote_id, "customer2", None))
    quote = await quote_with(client, "HELLO", "customer2", NEW)
    another = await place(client, quote.json()["id"], "customer2", None)
    assert another.status_code == 201, another.text
    for order, who in ((another.json(), "customer2"), (held[0], "customer")):  # each gives its voucher back
        await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth(who))
    assert (await place(client, quote_id, "customer2", None)).status_code == 201
