"""Refunds from the first word to the money (ADR-0041): what each reason gives back, who bears it, what the customer reads
while they wait, and what happens when the bank, the provider or the amount gets in the way."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from test_group_orders import paid_up
from test_money_fixes import (
    FakePaystack,
    paid_by_paystack,
    paystack_event,
    refund_event,
    refunds,
    use_paystack,
)
from test_order_watch import nobody_online

from conftest import PRINCIPALS, auth, idem
from gudmeal_api.domain.notices import Notice
from gudmeal_api.errors import PaymentProviderError
from gudmeal_api.ledger.tables import FinancialTransaction, PaymentRecord, RefundRecord

SHOP_ACCOUNT = "liability:restaurant:r-jollof-junction"
BANK = {"bank_code": "058", "account_number": "0123456789"}


async def books(client) -> dict[str, int]:
    ledger = (await client.get("/v1/admin/ledger", headers=auth("finance"))).json()
    assert ledger["trial_balance"]["debits_kobo"] == ledger["trial_balance"]["credits_kobo"]
    return {a["account"]: a["balance_kobo"] for a in ledger["accounts"]}


async def mine(client, order_id: str, who: str = "customer") -> list[dict]:
    r = await client.get(f"/v1/orders/{order_id}/refunds", headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def ask(client, order_id: str, who: str = "ops", **more):
    return await client.post(
        f"/v1/admin/orders/{order_id}/transition",
        json={"to": "refund_pending", "reason": "The customer called us", **more},
        headers=auth(who),
    )


async def decide(client, refund_id: str, approve: bool = True, who: str = "finance", **more):
    return await client.post(
        f"/v1/admin/refunds/{refund_id}/decision", json={"approve": approve, **more}, headers=auth(who)
    )


async def proposal(client, order_id: str, who: str = "support", **params):
    return await client.get(f"/v1/admin/orders/{order_id}/refund-proposal", params=params, headers=auth(who))


def sent_to(container, who: str) -> list:
    return [n for n in container.notifier.sent if n.recipient_uid == PRINCIPALS[who].uid]


# ------------------------------------------------------------------------------------------- orders that end early
async def test_who_called_it_off_and_why_is_on_the_refund(flow, client, container):
    await flow.limits(cancellations={"free_minutes_after_accept": 5})
    early, late, refused, slow = [await flow.paid_order() for _ in range(4)]
    await client.post(f"/v1/orders/{early['id']}/cancel", json={}, headers=auth("customer"))
    await flow.accept(late["id"])
    r = await client.post(f"/v1/orders/{late['id']}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 200, r.text
    r = await client.post(
        f"/v1/partner/restaurants/r-jollof-junction/orders/{refused['id']}/reject",
        json={"reason": "No more rice"},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text
    await container.orders.restaurant_timeout({"order_id": slow["id"]})
    seen = {}
    for order in (early, late, refused, slow):
        [row] = await refunds(container, order["id"])
        assert row.status == "succeeded" and row.amount_kobo == order["breakdown"]["total_kobo"]
        assert sum(row.parts.values()) == row.amount_kobo and row.parts["food"] == 1_360_000 + 240_000
        seen[row.reason_code] = row.requested_by
    assert seen == {
        "customer_cancelled": "customer",
        "cancelled_after_accept": "customer",
        "shop_rejected": "restaurant",
        "shop_timeout": "system",
    }


async def test_the_customer_follows_their_refund(flow, client, container):
    order, ref = await paid_by_paystack(flow, client, container, FakePaystack())
    total = order["breakdown"]["total_kobo"]
    assert await mine(client, order["id"]) == []
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    [row] = await mine(client, order["id"])
    assert row["status"] == "on_the_way" and row["amount_kobo"] == total and row["completed_at"] is None
    assert "10 working days" in row["text"]
    assert "Refund paid" not in flow.told("customer")  # Paystack has not said that it is

    await paystack_event(client, "refund.processed", refund_event(ref, total, "processed"))
    [row] = await mine(client, order["id"])
    assert row["status"] == "paid_back" and row["completed_at"] and row["text"].startswith("Paid back on ")
    note = sent_to(container, "customer")[-1]
    assert note.title == "Refund paid" and order["short_code"] in note.body and note.kind == Notice.ORDER
    assert note.data["order_id"] == order["id"]
    for who in ("customer2", "kitchen"):
        r = await client.get(f"/v1/orders/{order['id']}/refunds", headers=auth(who))
        assert r.status_code == 404


async def test_a_shop_that_cooked_for_nobody_is_paid(flow, client, container):
    """No rider was found: the customer gets everything back, and the shop is paid for food it could not sell."""
    await nobody_online(container)
    order = await flow.paid_order()
    await flow.accept(order["id"])
    await flow.ready(order["id"])
    await flow.sweep()
    await flow.later(order["id"], minutes=31)
    await flow.sweep()
    before = await books(client)
    r = await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 200, r.text
    [row] = await refunds(container, order["id"])
    earned = (await flow.doc(order["id"])).settlement.restaurant_earning_kobo
    assert row.reason_code == "no_rider" and (row.shop_kobo, row.rider_kobo) == (earned, 0)
    after = await books(client)
    assert after[SHOP_ACCOUNT] - before.get(SHOP_ACCOUNT, 0) == earned
    assert after["expense:compensation"] == earned and after["liability:customer_funds"] == 0
    assert (await flow.get(order["id"]))["refund_total_kobo"] == order["breakdown"]["total_kobo"]
    # The event comes a second time: nobody is paid twice.
    [event] = [p for topic, p in container.emitter.bus.published if topic == "order.refund_pending"]
    await container.handlers.dispatch("order.refund_pending", event)
    assert (await books(client))["expense:compensation"] == earned


async def test_the_team_calls_it_off_and_finance_agrees(flow, client, container):
    """Whatever the rules say: what the team asks for, somebody else agrees to. The rider who came is paid as well."""
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    await flow.ready(order["id"])
    r = await client.post(
        f"/v1/rider/deliveries/{order['id']}/arrived", json={"where": "shop"}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text
    assert (await ask(client, order["id"], refund_amount_kobo=5_000)).status_code == 422  # all or nothing
    assert (await ask(client, order["id"], reason_code="missing_item")).status_code == 422
    r = await ask(client, order["id"], reason_code="cancelled_after_preparation")
    assert r.status_code == 200, r.text
    [row] = (await client.get("/v1/admin/refunds?status=requested", headers=auth("finance"))).json()
    assert row["reason_label"] == "Cancelled after it was prepared"
    assert row["requested_by"] == PRINCIPALS["ops"].uid and row["requested_by_name"] == PRINCIPALS["ops"].name
    assert [x["status"] for x in await mine(client, order["id"])] == ["reviewing"]
    before = await books(client)
    assert before.get("expense:compensation", 0) == 0  # not before somebody has agreed

    done = await decide(client, row["id"], note="Power cut at the shop")
    assert done.status_code == 200 and done.json()["status"] == "succeeded", done.text
    assert done.json()["decided_by_name"] == PRINCIPALS["finance"].name
    # The order's page shows its refunds to everybody who may ask for one.
    page = {
        who: (await client.get(f"/v1/admin/orders/{order['id']}", headers=auth(who))).json()
        for who in ("support", "ops", "finance")
    }
    assert {tuple(r["id"] for r in seen["refunds"]) for seen in page.values()} == {(row["id"],)}
    assert page["support"]["refunds"][0]["status"] == "succeeded"
    after = await books(client)
    settlement = (await flow.doc(order["id"])).settlement
    rider_account = f"liability:rider:{PRINCIPALS[rider].uid}"
    assert after[SHOP_ACCOUNT] - before.get(SHOP_ACCOUNT, 0) == settlement.restaurant_earning_kobo
    assert after[rider_account] - before.get(rider_account, 0) == settlement.rider_pay_kobo
    audit = (await client.get(f"/v1/admin/audit?resource_id={row['id']}", headers=auth("admin"))).json()
    about = {"resource_type": "order", "resource_id": order["id"]}  # everything about an order, its money too
    whole = (await client.get("/v1/admin/audit", params=about, headers=auth("admin"))).json()
    assert {e["id"] for e in audit} < {e["id"] for e in whole}
    assert audit[0]["action"] == "refund.approved" and audit[0]["details"]["note"] == "Power cut at the shop"


# ------------------------------------------------------------------------------------------- after the delivery
async def test_the_rules_propose_a_refund_for_single_things(flow, client, container):
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    drinks = order["lines"][1]
    assert drinks["quantity"] == 2
    r = await proposal(client, order["id"])
    start = r.json()
    assert r.status_code == 200 and start["reason_code"] == "other" and not start["in_full"]
    assert {x["code"] for x in start["reasons"]} >= {"missing_item", "late_delivery"}
    assert start["left_kobo"] == order["breakdown"]["total_kobo"] == sum(start["paid"].values())
    r = await proposal(client, order["id"], reason_code="missing_item", lines="1:1")
    plan = r.json()["plan"]
    one = drinks["line_total_kobo"] // 2
    assert plan["amount_kobo"] == one and plan["parts"] == {"food": one} and plan["liability"] == "restaurant"
    assert (await proposal(client, order["id"], reason_code="shop_rejected")).status_code == 422
    assert (await proposal(client, order["id"], lines="nonsense")).status_code == 422
    assert (await proposal(client, order["id"], who="kitchen")).status_code == 403

    # Without an amount it is what the rules give.
    r = await ask(client, order["id"], reason_code="missing_item", lines=[{"line": 1, "quantity": 1}])
    assert r.status_code == 200, r.text
    [row] = await refunds(container, order["id"])
    assert (row.amount_kobo, row.liability, row.lines) == (one, "restaurant", [{"line": 1, "quantity": 1}])
    before = await books(client)
    assert (await decide(client, row.id)).json()["status"] == "succeeded"
    after = await books(client)
    assert before[SHOP_ACCOUNT] - after[SHOP_ACCOUNT] == one - one * 15 // 100
    assert (await flow.get(order["id"]))["status"] == "partially_refunded"
    approved, paid = sent_to(container, "customer")[-2:]
    assert (approved.title, paid.title) == ("Refund approved", "Refund paid")
    assert "₦2,500" in paid.body or f"₦{one // 100:,}" in paid.body

    # One bottle is left to refund, not two.
    left = (await proposal(client, order["id"], reason_code="missing_item")).json()
    assert [x["left"] for x in left["lines"]] == [2, 1]
    r = await ask(client, order["id"], reason_code="missing_item", lines=[{"line": 1, "quantity": 2}])
    assert r.status_code == 422 and "Only 1" in r.json()["error"]["message"]
    r = await ask(client, order["id"], reason_code="late_delivery")
    assert r.status_code == 200, r.text
    late = next(x for x in await refunds(container, order["id"]) if x.reason_code == "late_delivery")
    b = order["breakdown"]
    assert late.parts["delivery"] == b["delivery_fee_kobo"] and "food" not in late.parts
    assert late.liability == "platform" and late.amount_kobo == sum(late.parts.values())


async def test_money_is_only_offered_when_it_can_go_back(flow, client, container):
    """For an order that was never paid, or is over, the form promised the whole price, and its last step refused."""
    unpaid, ended = await flow.order("customer"), await flow.order("customer2")
    gone, with_rider, eaten = [await flow.paid_order() for _ in range(3)]
    r = await client.post(f"/v1/orders/{ended['id']}/cancel", json={}, headers=auth("customer2"))
    assert r.status_code == 200, r.text
    await client.post(f"/v1/orders/{gone['id']}/cancel", json={}, headers=auth("customer"))
    await flow.accept(with_rider["id"])
    rider = await flow.take(with_rider["id"])
    await flow.ready(with_rider["id"])
    await flow.collect(with_rider["id"], rider)
    await flow.deliver(eaten["id"])
    assert (await ask(client, eaten["id"], reason_code="late_delivery")).status_code == 200
    for order, why in (
        (unpaid, "not paid yet"),
        (ended, "before it was paid for"),
        (gone, "Everything was given back already"),
        (with_rider, "Choose “Stop it and look into it” on its page first"),
        (eaten, "not finished yet"),
    ):
        now = (await proposal(client, order["id"])).json()
        assert why in now["why_not"]
        assert (now["in_full"], now["left_kobo"], now["plan"]["amount_kobo"]) == (False, 0, 0), why
        assert {line["left"] for line in now["lines"]} == {0} and set(now["left"].values()) == {0}
        r = await ask(client, order["id"], reason="They wrote to us", refund_amount_kobo=100)
        assert r.status_code == 409 and why in r.json()["error"]["message"], r.text

    # The same words for whoever answers the customer's request about such an order.
    ticket = {"order_id": gone["id"], "category": "payment", "description": "Where is my money?"}
    ticket = (await client.post("/v1/support/tickets", json=ticket, headers=auth("customer"))).json()
    r = await client.patch(
        f"/v1/admin/support/tickets/{ticket['id']}",
        json={"status": "resolved", "resolution": "Sorry", "refund_amount_kobo": 100},
        headers=auth("ops"),
    )
    assert r.status_code == 409 and "Everything was given back" in r.json()["error"]["message"], r.text

    # Once that refund is made, the rest can be asked for; and an order that is stopped can be paid back.
    [late] = await refunds(container, eaten["id"])
    assert (await decide(client, late.id)).status_code == 200
    now = (await proposal(client, eaten["id"])).json()
    total = eaten["breakdown"]["total_kobo"]
    assert now["why_not"] is None and not now["in_full"] and now["left_kobo"] == total - late.amount_kobo
    r = await client.post(
        f"/v1/admin/orders/{with_rider['id']}/transition",
        json={"to": "disputed", "reason": "The rider had an accident"},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    now = (await proposal(client, with_rider["id"])).json()
    assert now["why_not"] is None and now["in_full"] and now["left_kobo"] == total


async def test_an_amount_by_hand_is_never_more_than_what_is_left(flow, client, container):
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    total = order["breakdown"]["total_kobo"]
    r = await ask(client, order["id"], refund_amount_kobo=total + 1)
    assert r.status_code == 422 and r.json()["error"]["details"]["refundable_kobo"] == total
    assert (await ask(client, order["id"], refund_amount_kobo=total - 100)).status_code == 200
    [row] = await refunds(container, order["id"])
    assert row.reason_code == "other" and sum(row.parts.values()) == total - 100
    assert (await decide(client, row.id)).status_code == 200
    r = await ask(client, order["id"], refund_amount_kobo=101)
    assert r.status_code == 422 and r.json()["error"]["details"]["refundable_kobo"] == 100
    assert (await ask(client, order["id"], refund_amount_kobo=100)).status_code == 200
    rest = next(x for x in await refunds(container, order["id"]) if x.amount_kobo == 100)
    assert (await decide(client, rest.id)).status_code == 200
    assert (await flow.get(order["id"]))["status"] == "refunded"
    ledger = await books(client)
    assert (
        ledger["liability:vat"] == 0 and ledger["revenue:service_fee"] == 0
    )  # nothing kept of what went back


async def test_a_complaint_leads_to_the_refund_its_kind_is_about(flow, client, container):
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    ticket = (
        await client.post(
            "/v1/support/tickets",
            json={"order_id": order["id"], "category": "wrong_order", "description": "This is not my rice"},
            headers=auth("customer"),
        )
    ).json()
    r = await client.patch(
        f"/v1/admin/support/tickets/{ticket['id']}",
        json={"status": "resolved", "resolution": "Sorry", "refund_amount_kobo": 300_000},
        headers=auth("support"),
    )
    assert r.status_code == 200, r.text
    [row] = await refunds(container, order["id"])
    assert (row.reason_code, row.liability, row.status) == ("wrong_item", "restaurant", "requested")
    assert row.requested_by == PRINCIPALS["support"].uid


# ------------------------------------------------------------------------------------------- a group's bill
async def test_everybody_in_a_group_sees_their_own_refund(client, container):
    order_id = (await paid_up(client))["order"]["id"]
    r = await client.post(
        f"/v1/partner/restaurants/r-jollof-junction/orders/{order_id}/reject",
        json={"reason": "Out of rice"},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text
    rows = await refunds(container, order_id)
    order = await container.repos.orders.get(order_id)
    whole = {p: sum((x.parts or {}).get(p, 0) for x in rows) for p in ("food", "delivery", "service", "vat")}
    b = order.breakdown
    assert whole["delivery"] == b.delivery_fee_kobo and whole["vat"] == b.vat_kobo
    assert sum(whole.values()) == b.total_kobo
    for who in ("customer", "customer2", "customer3"):
        [own] = await mine(client, order_id, who)
        assert own["status"] == "paid_back"
        assert sent_to(container, who)[-1].title == "Refund paid"
    assert sent_to(container, "customer2")[-1].kind == Notice.GROUP_ORDER
    assert sent_to(container, "customer")[-1].kind == Notice.ORDER


# ------------------------------------------------------------------------------------------- bank details
async def paid_by_transfer(flow, client) -> dict:
    order = await flow.order()
    r = await client.post(
        f"/v1/orders/{order['id']}/checkout", json={}, headers={**auth("customer"), **idem()}
    )
    ref = r.json()["reference"]
    done = f"/v1/dev/sandbox-checkout/{ref}/complete?outcome=success&channel=bank_transfer"
    assert (await client.post(done)).status_code == 303
    return order


async def test_the_customer_says_where_a_refund_should_go(flow, client, container):
    order = await paid_by_transfer(flow, client)
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    [row] = await mine(client, order["id"])
    assert row["status"] == "needs_details" and "Add your bank account" in row["text"]
    assert flow.told("customer")[-1] == "Where should your refund go?"
    url = f"/v1/orders/{order['id']}/refunds/{row['id']}/bank-details"
    assert (await client.post(url, json=BANK, headers=auth("customer2"))).status_code == 404
    bad = await client.post(url, json=BANK | {"account_number": "12"}, headers=auth("customer"))
    assert bad.status_code == 422

    look = await client.post(url, json=BANK, headers=auth("customer"))  # only a look
    assert look.json() == {
        "bank_name": "Guaranty Trust Bank",
        "account_name": "Refund (test account)",
        "sent": False,
    }
    assert [x["status"] for x in await mine(client, order["id"])] == ["needs_details"]
    r = await client.post(url, json=BANK | {"confirm": True}, headers=auth("customer"))
    assert r.status_code == 200 and r.json()["sent"], r.text
    assert r.json()["refund"]["status"] == "paid_back"
    [kept] = await refunds(container, order["id"])
    assert kept.sent_to == "Guaranty Trust Bank ••••6789"  # the number itself is not kept
    assert "0123456789" not in str(kept.__dict__)
    assert (await flow.get(order["id"]))["status"] == "refunded"
    again = await client.post(url, json=BANK | {"confirm": True}, headers=auth("customer"))
    assert again.status_code == 422  # and nobody can look up accounts with a refund that is done


async def test_a_refund_goes_on_at_paystack_with_the_account(flow, client, container, monkeypatch):
    """Paystack is told the account of the refund it holds; it is never asked for a second refund."""
    fake = FakePaystack()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    total = order["breakdown"]["total_kobo"]
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    await paystack_event(client, "refund.needs-attention", refund_event(ref, total, "needs-attention"))
    [row] = await mine(client, order["id"])
    url = f"/v1/admin/refunds/{row['id']}/bank-details"
    assert (await client.post(url, json=BANK, headers=auth("support"))).status_code == 403

    paystack = container.payments.providers["paystack"]

    async def refuse(*_, **__):
        raise PaymentProviderError("Could not resolve account")

    with monkeypatch.context() as m:
        m.setattr(paystack, "refund_to_account", refuse)
        r = await client.post(url, json=BANK | {"confirm": True}, headers=auth("finance"))
        assert r.status_code == 422 and "did not take that account" in r.json()["error"]["message"]
    [kept] = await refunds(container, order["id"])
    assert kept.status == "needs_attention" and kept.sent_to is None
    assert kept.provider_note == "provider error: Could not resolve account"

    r = await client.post(url, json=BANK | {"confirm": True}, headers=auth("finance"))
    assert r.status_code == 200 and r.json()["refund"]["status"] == "processing", r.text
    assert r.json()["refund"]["provider_note"] is None  # that was about the first account
    assert fake.accounts == [{"currency": "NGN", "account_number": "0123456789", "bank_id": "058"}]
    [row] = await mine(client, order["id"])
    assert row["status"] == "on_the_way" and "Guaranty Trust Bank ••••6789" in row["text"]
    await paystack_event(
        client, "refund.processed", refund_event(ref, total, "processed") | {"refund_reference": "9"}
    )
    assert [x["status"] for x in await mine(client, order["id"])] == ["paid_back"]


async def test_a_refund_the_bank_refused_is_on_its_way_for_the_customer(flow, client, container, monkeypatch):
    order = await flow.paid_order()

    async def refuse(**_):
        raise PaymentProviderError("Insufficient balance")

    monkeypatch.setattr(container.sandbox, "refund", refuse)
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    [row] = await mine(client, order["id"])
    assert row["status"] == "on_the_way" and "sorting it out" in row["text"]
    assert flow.told("customer")[-1] == "Your refund takes longer"
    [kept] = await refunds(container, order["id"])
    assert kept.provider_note == "provider error: Insufficient balance" and kept.decision_note is None


# ------------------------------------------------------------------------------------------- payments that do not fit
async def test_a_payment_of_another_amount_goes_back_and_the_customer_can_pay_again(flow, client, container):
    fake = FakePaystack()
    use_paystack(container, fake)
    order = await flow.order()
    pay = f"/v1/orders/{order['id']}/checkout"
    r = await client.post(pay, json={"provider": "paystack"}, headers={**auth("customer"), **idem()})
    ref, total = r.json()["reference"], order["breakdown"]["total_kobo"]
    fake.arrived = total - 5_000
    await paystack_event(client, "charge.success", {"id": 4099, "reference": ref})
    assert (await flow.get(order["id"]))["status"] == "pending_payment"
    await flow.sweep()
    alert = (await flow.alerts("finance"))["payment_check"]
    assert "arrived" in alert["text"]

    [odd] = (await client.get("/v1/admin/payments?status=flagged", headers=auth("finance"))).json()
    assert odd["received_kobo"] == total - 5_000
    url = f"/v1/admin/payments/{odd['id']}/resolve"

    async def resolve(action: str, who: str = "finance", note: str = "They typed it wrong"):
        return await client.post(url, json={"action": action, "note": note}, headers=auth(who))

    assert (await resolve("refund", who="support")).status_code == 403
    assert (await resolve("refund", note="")).status_code == 422
    r = await resolve("accept")  # it is not enough
    assert r.status_code == 422 and "arrived" in r.json()["error"]["message"]
    fake.refund = "processed"
    r = await resolve("refund")
    assert r.status_code == 200, r.text
    [row] = await refunds(container, order["id"])
    assert (row.amount_kobo, row.reason_code) == (total - 5_000, "payment_mismatch")
    assert flow.told("customer")[-1] == "Your payment goes back"
    await paystack_event(client, "refund.processed", refund_event(ref, total - 5_000, "processed"))
    assert (await resolve("refund")).status_code == 422  # decided
    assert (await books(client))["liability:customer_funds"] == 0

    r = await client.post(pay, json={}, headers={**auth("customer"), **idem()})
    assert r.status_code == 200, r.text
    await client.post(f"/v1/dev/sandbox-checkout/{r.json()['reference']}/complete?outcome=success")
    assert (await flow.get(order["id"]))["status"] == "submitted_to_restaurant"


async def test_a_wrong_payment_that_went_back_on_the_providers_pages_is_closed(flow, client, container):
    fake = FakePaystack()
    use_paystack(container, fake)
    order = await flow.order()
    r = await client.post(
        f"/v1/orders/{order['id']}/checkout",
        json={"provider": "paystack"},
        headers={**auth("customer"), **idem()},
    )
    ref, came = r.json()["reference"], order["breakdown"]["total_kobo"] - 5_000
    fake.arrived = came
    await paystack_event(client, "charge.success", {"id": 4099, "reference": ref})
    [odd] = (await client.get("/v1/admin/payments?status=flagged", headers=auth("finance"))).json()
    fake.payment = "reversed"  # what Paystack calls one that went back in full
    await paystack_event(client, "refund.processed", refund_event(ref, came, "processed"))
    alert = (await flow.alerts("finance"))["books_differ"]
    assert '"Give it back" on the Payments page' in alert["text"]

    async def resolve(action: str):
        body = {"action": action, "note": "It went back at Paystack"}
        return await client.post(
            f"/v1/admin/payments/{odd['id']}/resolve", json=body, headers=auth("finance")
        )

    r = await resolve("accept")
    assert (
        r.status_code == 409
        and "went back on the payment provider's own pages" in r.json()["error"]["message"]
    )
    r = await resolve("refund")
    assert (r.status_code, r.json()["status"]) == (200, "failed"), r.text
    assert not await refunds(container, order["id"]) and not await books(client)
    await flow.sweep()
    assert "payment_check" not in await flow.alerts("finance")
    assert (await resolve("refund")).status_code == 422  # decided


async def test_a_flagged_payment_that_was_right_after_all_is_taken(flow, client, container):
    order = await flow.order()
    r = await client.post(
        f"/v1/orders/{order['id']}/checkout", json={}, headers={**auth("customer"), **idem()}
    )
    ref, total = r.json()["reference"], order["breakdown"]["total_kobo"]
    container.sandbox.charges[ref].amount_kobo = total - 1
    await client.post(f"/v1/dev/sandbox-checkout/{ref}/complete?outcome=success")
    container.sandbox.charges[ref].amount_kobo = total  # the provider had said it wrong
    [odd] = (await client.get("/v1/admin/payments?status=flagged", headers=auth("finance"))).json()
    r = await client.post(
        f"/v1/admin/payments/{odd['id']}/resolve",
        json={"action": "accept", "note": "The provider corrected it"},
        headers=auth("finance"),
    )
    assert r.status_code == 200 and r.json()["status"] == "succeeded", r.text
    assert (await flow.get(order["id"]))["status"] == "submitted_to_restaurant"


async def test_a_second_payment_goes_back_and_the_customer_hears_why(flow, client, container):
    fake = FakePaystack()
    use_paystack(container, fake)
    order = await flow.order()
    pay = f"/v1/orders/{order['id']}/checkout"
    refs = {}
    for provider in ("local_sandbox", "paystack"):
        r = await client.post(pay, json={"provider": provider}, headers={**auth("customer"), **idem()})
        refs[provider] = r.json()["reference"]
    await client.post(f"/v1/dev/sandbox-checkout/{refs['local_sandbox']}/complete?outcome=success")
    await paystack_event(client, "charge.success", {"id": 4099, "reference": refs["paystack"]})
    [row] = await refunds(container, order["id"])
    assert row.reason_code == "duplicate_payment" and row.requested_by == "system"
    assert "You paid twice" in flow.told("customer")
    # The order itself has everything left to refund.
    left = (await proposal(client, order["id"])).json()
    assert left["left_kobo"] == order["breakdown"]["total_kobo"]


# ------------------------------------------------------------------------------------------- the customer's bank
def dispute(ref: str, **more) -> dict:
    return {
        "id": 2867,
        "status": "awaiting-merchant-feedback",
        "category": "fraud",
        "dueAt": "2026-12-30T18:00:00.000Z",
        "transaction": {"id": 4099, "reference": ref, "amount": 1},
        **more,
    }


@pytest.mark.parametrize("given", [True, False])
async def test_a_chargeback_is_answered_in_time_and_on_the_books(flow, client, container, given):
    order, ref = await paid_by_paystack(flow, client, container, FakePaystack())
    total = order["breakdown"]["total_kobo"]
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    await flow.ready(order["id"])
    await flow.collect(order["id"], rider)
    code = (await flow.codes(order["id"]))["delivery_code"]
    await client.post(f"/v1/rider/deliveries/{order['id']}/deliver", json={"code": code}, headers=auth(rider))
    for _ in range(2):  # and a reminder is no second alert
        assert (await paystack_event(client, "charge.dispute.create", dispute(ref))).status_code == 200
    alert = (await flow.alerts("finance"))["chargeback"]
    assert alert["priority"] == "urgent" and "7:00 PM on 30 December" in alert["text"]
    assert "chargeback" not in await flow.alerts("support")
    await flow.sweep()
    assert "chargeback" in await flow.alerts("finance")  # it does not go away by itself

    end = dispute(
        ref,
        status="resolved",
        resolution="merchant-accepted" if given else "declined",
        refund_amount=total if given else 0,
    )
    before = await books(client)
    for _ in range(2):
        assert (await paystack_event(client, "charge.dispute.resolve", end)).status_code == 200
    assert "chargeback" not in await flow.alerts("finance")
    rows = await refunds(container, order["id"])
    now = await flow.get(order["id"])
    assert now["status"] == "completed"
    if not given:
        assert rows == [] and now["refund_total_kobo"] == 0
        return
    assert [(x.reason_code, x.status, x.amount_kobo, x.liability) for x in rows] == [
        ("chargeback", "succeeded", total, "platform")
    ]
    assert now["refund_total_kobo"] == total
    after = await books(client)
    assert before["cash:paystack"] - after["cash:paystack"] == total
    assert "Refund paid" not in flow.told("customer")  # their bank did it, not we
    r = await ask(client, order["id"], refund_amount_kobo=100)
    assert r.status_code == 422  # nothing is left to refund


async def test_a_dispute_about_a_payment_that_is_not_on_our_books(flow, client, container):
    """The bank wants its answer in time all the same. Only the log knew of it."""
    use_paystack(container, FakePaystack())
    strange = dispute("SHOP-PAGE-1", refund_amount=250_000)
    assert (await paystack_event(client, "charge.dispute.create", strange)).status_code == 200
    alert = (await flow.alerts("finance"))["chargeback"]
    assert alert["priority"] == "urgent" and alert["order_id"] is None
    assert "SHOP-PAGE-1 is disputed: ₦2,500." in alert["text"] and "7:00 PM on 30 December" in alert["text"]
    assert "not on our books" in alert["text"]
    before = await books(client)
    over = dispute("SHOP-PAGE-1", refund_amount=250_000, status="resolved", resolution="merchant-accepted")
    assert (await paystack_event(client, "charge.dispute.resolve", over)).status_code == 200
    assert "chargeback" not in await flow.alerts("finance")
    assert await books(client) == before


async def test_a_refund_made_on_the_providers_pages_is_noticed(flow, client, container):
    order, ref = await paid_by_paystack(flow, client, container, FakePaystack())
    await paystack_event(client, "refund.processed", refund_event(ref, 40_000, "processed"))
    alert = (await flow.alerts("finance"))["books_differ"]
    assert "₦400" in alert["text"] and ref in alert["text"]
    assert (await flow.get(order["id"]))["refund_total_kobo"] == 0


# ------------------------------------------------------------------------------------------- the daily check
async def yesterday(container) -> None:
    """Everything that was paid and refunded so far happened yesterday, here and at the provider."""
    container.sandbox.started_at -= timedelta(days=3)
    back = timedelta(days=1)
    async with container.db.transaction() as s:
        for payment in await s.scalars(select(PaymentRecord)):
            payment.paid_at = payment.paid_at - back if payment.paid_at else None
    for charge in container.sandbox.charges.values():
        charge.paid_at = charge.paid_at - back if charge.paid_at else None


async def check(client) -> dict:
    r = await client.post("/internal/jobs/daily-check", headers={"X-Internal-Token": "test-internal-secret"})
    assert r.status_code == 200, r.text
    return r.json()


async def test_the_daily_check_books_the_fees_once(flow, client, container):
    paid = await flow.paid_order()
    await yesterday(container)
    done = await check(client)
    assert (done["days"], done["checked"]) == (1, 1)
    assert (done["changed"], done["errors"], done["differences"]) == (0, 0, 0)
    fee = container.sandbox.charges[paid["payment_reference"]].fee_kobo
    assert (await books(client))["expense:provider_fees"] == fee > 0
    await check(client)
    assert (await books(client))["expense:provider_fees"] == fee
    runs = (await client.get("/v1/admin/checks", headers=auth("finance"))).json()
    assert len(runs) == 2 and runs[0]["details"] == [] and runs[0]["finished_at"]
    assert (await client.get("/v1/admin/checks", headers=auth("support"))).status_code == 403
    assert "books_differ" not in await flow.alerts("finance")


async def test_the_daily_check_finds_what_does_not_match(flow, client, container):
    known, forgotten = await flow.paid_order(), await flow.paid_order()
    lost = await flow.order()
    r = await client.post(
        f"/v1/orders/{lost['id']}/checkout", json={}, headers={**auth("customer"), **idem()}
    )
    ref = r.json()["reference"]
    container.sandbox.complete(ref, success=True)  # its message never comes
    await container.sandbox.initialize(
        reference="BY-HAND-1",
        amount_kobo=70_000,
        email="x@example.com",
        currency="NGN",
        callback_url="",
        metadata={},
    )
    container.sandbox.complete("BY-HAND-1", success=True)
    await yesterday(container)
    del container.sandbox.charges[forgotten["payment_reference"]]
    result = await check(client)
    assert result["changed"] == 1 and result["differences"] == 2
    assert (await flow.get(lost["id"]))["status"] == "submitted_to_restaurant"  # paid after all
    [run] = (await client.get("/v1/admin/checks", headers=auth("finance"))).json()
    found = {d["what"]: d for d in run["details"]}
    assert found["unknown_payment"]["reference"] == "BY-HAND-1"
    assert found["missing_at_provider"]["order_id"] == forgotten["id"]
    text = (await flow.alerts("finance"))["books_differ"]["text"]
    assert "BY-HAND-1" in text and forgotten["payment_reference"] in text
    assert known["payment_reference"] not in text

    # Finance looked into it, and asks again.
    again = await client.post("/v1/admin/checks", json={"day": run["day"]}, headers=auth("finance"))
    assert again.status_code == 200 and again.json()["differences"] == 2
    assert (
        await client.post("/v1/admin/checks", json={"day": "2020-01-01"}, headers=auth("finance"))
    ).status_code == 422


async def test_a_check_that_could_not_be_finished_is_made_up_for(flow, client, container, monkeypatch):
    async def down(*_):
        raise PaymentProviderError("Paystack is unreachable")

    await yesterday(container)
    with monkeypatch.context() as m:
        m.setattr(container.sandbox, "charges_between", down)
        assert (await check(client))["errors"] == 1
    alert = (await flow.alerts("finance"))["books_differ"]
    assert alert["title"] == "The books could not be compared yet"  # not that they don't match
    assert (
        alert["text"].startswith("The test sandbox could not be compared") and "Check again" in alert["text"]
    )
    later = container.money_checks
    real = later._unfinished
    seen = []

    async def spy(day):
        seen.append(day)
        return await real(day)

    monkeypatch.setattr(later, "_unfinished", spy)
    result = await check(client)
    assert (result["days"], result["errors"]) == (1, 0) and len(seen) == 6  # the rest of the week


async def test_the_sandbox_does_not_call_a_day_empty_that_it_never_saw(flow, client, container):
    """After a restart it knows no payments any more; our books do."""
    await flow.paid_order()
    assert (await check(client))["errors"] == 1


# ------------------------------------------------------------------------------------------- the report
async def test_the_money_report_adds_up(flow, client, container):
    kept, gone = await flow.paid_order(), await flow.paid_order()
    await flow.deliver(kept["id"])
    await client.post(f"/v1/orders/{gone['id']}/cancel", json={}, headers=auth("customer"))
    async with container.db.session() as s:
        day = (await s.scalar(select(FinancialTransaction.created_at).limit(1))).date().isoformat()
    period = {"from": "2026-01-01" if day < "2026-01-01" else day[:4] + "-01-01", "to": day[:4] + "-12-31"}
    r = await client.get("/v1/admin/reports/money", params=period, headers=auth("finance"))
    assert r.status_code == 200, r.text
    report = r.json()
    total, b = kept["breakdown"]["total_kobo"], kept["breakdown"]
    assert report["received_kobo"] == 2 * total and report["refunded_kobo"] == total
    assert (report["orders_completed"], report["refunds"]) == (1, 1)
    income = {x["key"]: x["amount_kobo"] for x in report["income"]}
    assert income["service_fee"] == b["service_fee_kobo"] + b["small_order_fee_kobo"]
    assert report["vat_kobo"] == b["vat_kobo"]
    costs = sum(x["amount_kobo"] for x in report["costs"])
    assert report["result_kobo"] == sum(income.values()) - costs
    owed = report["owed_change"]
    assert total == report["result_kobo"] + report["vat_kobo"] + owed["restaurant"] + owed["rider"]
    assert owed["customer"] == 0  # nobody waits for an order they have paid for
    await flow.paid_order()
    report = (await client.get("/v1/admin/reports/money", params=period, headers=auth("finance"))).json()
    assert report["owed_change"]["customer"] == total
    came, went = (
        report["received_kobo"],
        report["refunded_kobo"] + report["provider_fees_kobo"] + report["paid_out_kobo"],
    )
    assert came - went == report["result_kobo"] + report["vat_kobo"] + sum(report["owed_change"].values())
    assert (
        await client.get("/v1/admin/reports/money", params=period, headers=auth("ops"))
    ).status_code == 403
    wrong = {"from": "2026-12-31", "to": "2026-12-01"}
    r = await client.get("/v1/admin/reports/money", params=wrong, headers=auth("finance"))
    assert r.status_code == 422

    r = await client.get("/v1/admin/reports/transactions.csv", params=period, headers=auth("finance"))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().splitlines()
    assert lines[0].startswith("Date,Time,Transaction") and len(lines) > 8
    assert any("order_settlement" in x and SHOP_ACCOUNT in x for x in lines)


# ------------------------------------------------------------------------------------------- too late to pay
async def test_nobody_pays_for_what_is_sold_out(flow, client, container):
    order = await flow.order()
    pay = {"url": f"/v1/orders/{order['id']}/checkout", "json": {}}
    await container.repos.items.update("jj-party-jollof", {"is_available": False})
    r = await client.post(**pay, headers={**auth("customer"), **idem()})
    error = r.json()["error"]
    assert r.status_code == 409 and error["code"] == "no_longer_available"
    assert len(error["details"]["items"]) == 1 and "sold out" in error["message"]
    await container.repos.items.update("jj-party-jollof", {"is_available": True})
    await container.repos.restaurants.update("r-jollof-junction", {"is_accepting_orders": False})
    r = await client.post(**pay, headers={**auth("customer"), **idem()})
    assert r.status_code == 409 and "not taking orders right now" in r.json()["error"]["message"]
    await container.repos.restaurants.update("r-jollof-junction", {"is_accepting_orders": True})
    group = await container.repos.option_groups.get("r-jollof-junction-protein")
    gone = [c.model_copy(update={"is_available": c.id != "chicken"}).model_dump() for c in group.choices]
    await container.repos.option_groups.update(group.id, {"choices": gone})
    assert (await client.post(**pay, headers={**auth("customer"), **idem()})).status_code == 409
    back = [c.model_dump() for c in group.choices]
    await container.repos.option_groups.update(group.id, {"choices": back})
    assert (await client.post(**pay, headers={**auth("customer"), **idem()})).status_code == 200


async def test_a_refund_on_record_holds_its_amount_until_it_is_decided(flow, client, container):
    """Two members of the team ask for the same order at the same time: the second one cannot take more than is left."""
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    total = order["breakdown"]["total_kobo"]
    assert (await ask(client, order["id"], refund_amount_kobo=total - 1_000)).status_code == 200
    [row] = await refunds(container, order["id"])
    async with container.db.session() as s:
        rec = await s.get(RefundRecord, row.id)
        payment = await s.get(PaymentRecord, rec.payment_id)
        assert await container.payments._refundable(s, payment) == 1_000
    assert "not finished yet" in (await proposal(client, order["id"])).json()["why_not"]
    assert (await decide(client, row.id)).status_code == 200
    assert (await proposal(client, order["id"])).json()["left_kobo"] == 1_000


async def test_a_refund_nobody_decides_about_comes_up_again(flow, client, container):
    """The customer reads 'We are looking at it': that must not stay so because finance forgot."""
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    await ask(client, order["id"], reason_code="quality", lines=[{"line": 0, "quantity": 1}])
    [row] = await mine(client, order["id"])
    assert row["status"] == "reviewing"

    async def asked(ago: timedelta) -> None:
        async with container.db.transaction() as s:
            rec = await s.get(RefundRecord, row["id"])
            rec.created_at = datetime.now(UTC) - ago

    await asked(timedelta(hours=23))
    await flow.sweep()
    assert "refund_waiting" not in await flow.alerts("finance")
    await asked(timedelta(hours=25))
    await flow.sweep()
    alert = (await flow.alerts("finance"))["refund_waiting"]
    assert alert["order_id"] == order["id"] and "Decide about it on the Refunds page" in alert["text"]
    assert "refund_waiting" not in await flow.alerts("support")  # it is about money
    assert (await decide(client, row["id"])).status_code == 200
    await flow.sweep()
    assert "refund_waiting" not in await flow.alerts("finance")
