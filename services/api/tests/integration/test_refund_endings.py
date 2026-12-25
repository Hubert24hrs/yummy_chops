"""How an order goes on once its refund has ended, whichever way: paid back, refused, tried again, or told to nobody
(ADR-0041). And when a customer can pay for an order again."""

from __future__ import annotations

from datetime import timedelta

import pytest
from test_group_orders import paid_up
from test_money_fixes import FakePaystack, paystack_event, refund_event, refunds, use_paystack
from test_refund_journeys import ask, decide, proposal

from conftest import PRINCIPALS, auth, idem
from gudmeal_api.errors import PaymentProviderError

SOON = timedelta(seconds=-60)  # the sweep looks at what happened this long ago


async def group(client) -> tuple[str, int]:
    """Three friends paid for an order together."""
    order = (await paid_up(client))["order"]
    return order["id"], order["breakdown"]["total_kobo"]


def told(container, who: str) -> list[str]:
    return [n.title for n in container.notifier.sent if n.recipient_uid == PRINCIPALS[who].uid]


async def by_payer(container, order_id: str) -> dict[str, str]:
    """The refunds of a group's order: id by the friend it goes to."""
    payers = {
        p["id"]: next(name for name, who in PRINCIPALS.items() if who.uid == p["customer_id"])
        for p in await container.payments.group_share_payments(order_id)
    }
    return {payers[r.payment_id]: r.id for r in await refunds(container, order_id)}


async def retry(client, refund_id: str):
    return await client.post(f"/v1/admin/refunds/{refund_id}/retry", headers=auth("finance"))


async def test_the_last_share_is_paid_back_when_it_is_tried_again(flow, client, container, monkeypatch):
    order_id, total = await group(client)
    real, calls = container.sandbox.refund, []

    async def one_fails(**what):
        calls.append(what)
        if len(calls) == 1:
            raise PaymentProviderError("Insufficient balance")
        return await real(**what)

    monkeypatch.setattr(container.sandbox, "refund", one_fails)
    r = await client.post(
        f"/v1/partner/restaurants/r-jollof-junction/orders/{order_id}/reject",
        json={"reason": "Out of rice"},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text
    assert (await flow.get(order_id))["status"] == "refund_pending"  # one of them still waits for their money
    [failed] = [x for x in await refunds(container, order_id) if x.status == "failed"]
    assert (await retry(client, failed.id)).json()["status"] == "succeeded"
    now = await flow.get(order_id)
    assert (now["status"], now["refund_total_kobo"]) == ("refunded", total)


@pytest.mark.parametrize("refused_first", [True, False])
async def test_one_share_is_refused_before_the_order_arrived(flow, client, container, refused_first):
    """Whichever is decided last, our team has to look at the order again. What went back is on it."""
    order_id, total = await group(client)
    assert (await ask(client, order_id)).status_code == 200
    rows = await by_payer(container, order_id)
    kobo = {r.id: r.amount_kobo for r in await refunds(container, order_id)}
    refused, *paid = rows.values()
    steps = [(refused, False), *((one, True) for one in paid)]
    for refund_id, agree in steps if refused_first else reversed(steps):
        assert (await flow.get(order_id))["status"] == "refund_pending"
        assert (await decide(client, refund_id, agree, note="Not this one")).status_code == 200
    now = await flow.get(order_id)
    assert now["status"] == "disputed" and now["refund_total_kobo"] == total - kobo[refused]
    # What is left can still go back, and then all of it did.
    assert (await proposal(client, order_id)).json()["left_kobo"] == kobo[refused]
    assert (await ask(client, order_id)).status_code == 200
    [last] = [r for r in await refunds(container, order_id) if r.status == "requested"]
    assert last.amount_kobo == kobo[refused] and last.payment_id
    assert (await decide(client, last.id)).status_code == 200
    now = await flow.get(order_id)
    assert (now["status"], now["refund_total_kobo"]) == ("refunded", total)


async def test_one_share_is_refused_after_the_order_arrived(flow, client, container):
    """The friend whose money it was hears it, and not the one who ordered."""
    order_id, _ = await group(client)
    await flow.deliver(order_id)
    assert (await ask(client, order_id, refund_amount_kobo=300_000)).status_code == 200
    rows = await by_payer(container, order_id)
    kobo = {r.id: r.amount_kobo for r in await refunds(container, order_id)}
    assert set(rows) == {"customer", "customer2", "customer3"}
    for who, refund_id in rows.items():
        await decide(client, refund_id, who != "customer2", note="She ate it")
    now = await flow.get(order_id)
    assert now["status"] == "partially_refunded"
    assert now["refund_total_kobo"] == 300_000 - kobo[rows["customer2"]]
    assert "Refund not approved" in told(container, "customer2")
    assert "Refund not approved" not in told(container, "customer") + told(container, "customer3")
    assert "She ate it" not in str([n.body for n in container.notifier.sent])  # the note is for the team


async def test_the_last_two_shares_end_at_the_same_moment(flow, client, container, monkeypatch):
    """Both are paid before anybody hears of either: the order looks for itself how far it is."""
    order_id, total = await group(client)
    await ask(client, order_id)
    real = container.relay.relay_pending

    async def later(**_):
        return 0

    monkeypatch.setattr(container.relay, "relay_pending", later)
    for refund_id in (await by_payer(container, order_id)).values():
        assert (await decide(client, refund_id)).json()["status"] == "succeeded"
    assert (await flow.get(order_id))["status"] == "refund_pending"
    monkeypatch.setattr(container.relay, "relay_pending", real)
    await container.relay.relay_pending()
    now = await flow.get(order_id)
    assert (now["status"], now["refund_total_kobo"]) == ("refunded", total)
    history = (await client.get(f"/v1/orders/{order_id}/events", headers=auth("customer"))).json()
    assert [e["to_status"] for e in history].count("refunded") == 1


async def test_the_order_never_heard_that_its_refund_was_paid(flow, client, container, monkeypatch):
    order = await flow.paid_order()

    async def nobody_listens(*_, **__) -> bool:
        return False

    with monkeypatch.context() as m:
        m.setattr(container.orders, "refunds_over", nobody_listens)
        r = await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
        assert r.status_code == 200, r.text
    assert [r.status for r in await refunds(container, order["id"])] == ["succeeded"]
    assert (await flow.get(order["id"]))["status"] == "refund_pending"
    done = await container.orders.repair_lost_events(SOON)
    assert (done["refunds_restarted"], done["refunds_finished"]) == (0, 1)
    now = await flow.get(order["id"])
    assert (now["status"], now["refund_total_kobo"]) == ("refunded", order["breakdown"]["total_kobo"])
    assert (await container.orders.repair_lost_events(SOON))["refunds_finished"] == 0


async def test_a_second_refund_is_refused(flow, client, container):
    """The first one was paid: the order goes back to what it was, and is not made to look as if nothing went back."""
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    for kobo, agree in ((200_000, True), (100_000, False)):
        assert (await ask(client, order["id"], refund_amount_kobo=kobo)).status_code == 200
        [row] = [r for r in await refunds(container, order["id"]) if r.status == "requested"]
        await decide(client, row.id, agree, note="It was all there")
    now = await flow.get(order["id"])
    assert (now["status"], now["refund_total_kobo"]) == ("partially_refunded", 200_000)
    assert told(container, "customer")[-1] == "Refund not approved"


# ---- paying again ------------------------------------------------------------------------------------------------


async def pays_wrong(flow, client, container, fake: FakePaystack) -> tuple[str, str]:
    """Another amount arrived than the order costs. Returns the order and the payment."""
    use_paystack(container, fake)
    order = await flow.order()
    r = await checkout(client, order["id"])
    ref = r.json()["reference"]
    fake.arrived = order["breakdown"]["total_kobo"] - 5_000
    await paystack_event(client, "charge.success", {"id": 4099, "reference": ref})
    fake.arrived = None
    return order["id"], ref


async def checkout(client, order_id: str, provider: str = "paystack"):
    return await client.post(
        f"/v1/orders/{order_id}/checkout",
        json={"provider": provider},
        headers={**auth("customer"), **idem()},
    )


@pytest.mark.parametrize("fails", [False, True])
async def test_after_a_payment_of_another_amount_went_back(flow, client, container, fails):
    """They were told that they can pay again. The provider takes days for the first payment, or has to be asked twice."""
    fake = FakePaystack()
    order_id, ref = await pays_wrong(flow, client, container, fake)
    [odd] = (await client.get("/v1/admin/payments?status=flagged", headers=auth("finance"))).json()
    r = await client.post(
        f"/v1/admin/payments/{odd['id']}/resolve",
        json={"action": "refund", "note": "They typed it wrong"},
        headers=auth("finance"),
    )
    assert r.status_code == 200, r.text
    [back] = await refunds(container, order_id)
    if fails:
        fake.refund = "failed"
        await paystack_event(client, "refund.failed", refund_event(ref, back.amount_kobo, "failed"))
    assert (await refunds(container, order_id))[0].status == ("failed" if fails else "processing")
    r = await checkout(client, order_id, "local_sandbox")
    assert r.status_code == 200, r.text
    await client.post(f"/v1/dev/sandbox-checkout/{r.json()['reference']}/complete?outcome=success")
    assert (await flow.get(order_id))["status"] == "submitted_to_restaurant"
    assert (await checkout(client, order_id)).status_code == 409  # it is not waiting for money any more
    # The sweep leaves both payments alone: one is right, and the other is on its way back.
    assert (await container.orders.repair_lost_events(SOON))["late_payments_refunded"] == 0
    assert len(await refunds(container, order_id)) == 1
