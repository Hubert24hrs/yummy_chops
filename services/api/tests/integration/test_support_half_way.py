"""A step of the support desk that ended half-way: it can be taken again, whoever asked hears of it once, and money is asked for
once."""

from __future__ import annotations

import pytest
from test_money_fixes import refunds
from test_support_tickets import DESK, MINE, answer, ask, data_url, desk, do, seen
from test_what_stopped import fails_once, loses

from conftest import auth

SORRY = {
    "status": "resolved",
    "resolution": "Sorry! You get it back.",
    "reason_code": "missing_item",
    "lines": [{"line": 0, "quantity": 1}],
}


async def press(client, ticket: dict, body: dict, *, fails: bool = False):
    if not fails:
        return await client.patch(f"{DESK}/{ticket['id']}", json=body, headers=auth("ops"))
    with pytest.raises(ConnectionError):
        await client.patch(f"{DESK}/{ticket['id']}", json=body, headers=auth("ops"))


@pytest.mark.parametrize("stops_at", ["the news", "the log of what our team does"])
async def test_an_answer_reaches_whoever_asked(flow, client, container, monkeypatch, stops_at):
    ticket = await ask(client)
    told = "Your request is solved"
    body = {"status": "resolved", "resolution": "It is on its way", "note": "Rang the shop"}
    with monkeypatch.context() as m:
        if stops_at == "the news":
            fails_once(m, container.support, "_tell")
        else:
            fails_once(m, container.support.audit, "record")
        await press(client, ticket, body, fails=True)
    assert flow.told("customer").count(told) == (0 if stops_at == "the news" else 1)
    for _ in range(2):
        assert (await press(client, ticket, body)).status_code == 200
    assert flow.told("customer").count(told) == 1
    after = await seen(client, ticket, "support")
    assert [m["text"] for m in after["messages"]] == ["It is on its way"]
    assert [n["text"] for n in after["notes"]] == ["Rang the shop"]


async def test_two_answers_with_the_same_words(flow, client):
    """Only what was sent twice is told once: here they had written again."""
    ticket = await ask(client)
    for n in (1, 2):
        await answer(client, ticket, resolution="We are looking for the rider")
        assert (await do(client, ticket, "reply", text=f"Still waiting, {n}")).status_code == 200
    assert flow.told("customer")[1:] == ["We're looking into your request", "We answered your request"]


async def test_money_back_is_asked_for_once(flow, client, container, monkeypatch):
    order_id = (await flow.paid_order())["id"]
    await flow.deliver(order_id)
    ticket = await ask(client, order_id=order_id, lines=[{"line": 0, "quantity": 1}])
    with monkeypatch.context() as m:
        fails_once(m, container.support, "_change")
        await press(client, ticket, SORRY, fails=True)
    [asked] = await refunds(container, order_id)
    assert (await seen(client, ticket))["status"] == "open"

    # Another amount now would be one that nobody asked for.
    r = await press(client, ticket, {**SORRY, "refund_amount_kobo": asked.amount_kobo + 100})
    assert r.status_code == 409 and "was already asked for with this ticket" in r.json()["error"]["message"]
    r = await press(client, ticket, SORRY)
    assert r.status_code == 200, r.text
    assert r.json()["refund"]["amount_kobo"] == asked.amount_kobo and "refund_steps" not in r.json()
    assert [m["text"] for m in (await seen(client, ticket))["messages"]] == ["Sorry! You get it back."]
    assert flow.told("customer").count("Your request is solved") == 1
    assert [r.id for r in await refunds(container, order_id)] == [asked.id]


async def test_the_money_was_back_before_the_answer(flow, client, container, monkeypatch):
    """Finance was faster than whoever answers. Pressing again must not pay it back a second time; another refund for the same
    ticket is possible once the answer is saved."""
    order_id = (await flow.paid_order())["id"]
    await flow.deliver(order_id)
    ticket = await ask(client, order_id=order_id, lines=[{"line": 0, "quantity": 1}])
    body = {"status": "resolved", "resolution": "₦500 for the cold soup", "refund_amount_kobo": 50_000}
    with monkeypatch.context() as m:
        fails_once(m, container.support, "_change")
        await press(client, ticket, body, fails=True)
    [first] = await refunds(container, order_id)
    url = "/v1/admin/refunds/{}/decision"
    r = await client.post(url.format(first.id), json={"approve": True}, headers=auth("finance"))
    assert r.status_code == 200, r.text
    assert (await flow.doc(order_id)).status == "partially_refunded"
    assert (await press(client, ticket, body)).status_code == 200
    assert len(await refunds(container, order_id)) == 1

    more = {"resolution": "And ₦300 for the drink", "refund_amount_kobo": 30_000}
    assert (await press(client, ticket, more)).status_code == 200
    assert sorted(r.amount_kobo for r in await refunds(container, order_id)) == [30_000, 50_000]


async def test_finance_said_no_before_the_answer(flow, client, container, monkeypatch):
    """Then the money is asked for again: the first request is over."""
    order_id = (await flow.paid_order())["id"]
    await flow.deliver(order_id)
    ticket = await ask(client, order_id=order_id)
    body = {"resolution": "You get ₦500 back", "refund_amount_kobo": 50_000}
    with monkeypatch.context() as m:
        fails_once(m, container.support, "_change")
        await press(client, ticket, body, fails=True)
    [first] = await refunds(container, order_id)
    r = await client.post(
        f"/v1/admin/refunds/{first.id}/decision",
        json={"approve": False, "note": "Which soup?"},
        headers=auth("finance"),
    )
    assert r.status_code == 200, r.text
    assert (await press(client, ticket, body)).status_code == 200
    assert sorted(r.status for r in await refunds(container, order_id)) == ["rejected", "requested"]


@pytest.mark.parametrize("words", ["Nobody came to my door", ""])
async def test_it_never_came_is_a_request_also_when_the_news_got_lost(
    flow, client, container, monkeypatch, words
):
    order_id = (await flow.paid_order())["id"]
    await flow.deliver(order_id)
    with monkeypatch.context() as m:
        loses(m, container, "order.disputed")
        r = await client.post(
            f"/v1/orders/{order_id}/dispute", json={"reason": words}, headers=auth("customer")
        )
    assert r.json()["status"] == "disputed", r.text
    [ticket] = (await client.get(MINE, headers=auth("customer"))).json()
    assert ticket["description"] == (words or "It never came") and ticket["messages"] == []
    assert await desk(client) == [ticket["id"]]
    # The news comes after all.
    step = await container.orders.last_step(order_id, "disputed")
    news = {"order_id": order_id, "event_id": step.id, "actor_type": "customer"}
    await container.handlers.dispatch(
        "order.disputed", {**news, "metadata": {"reason": words or "It never came"}}
    )
    [same] = (await client.get(MINE, headers=auth("customer"))).json()
    assert (same["id"], same["messages"]) == (ticket["id"], [])


async def test_a_photo_that_is_sent_again_stays(client, container, monkeypatch):
    ticket = await ask(client)
    assert (await do(client, ticket, "photos", **data_url())).status_code in (200, 201)
    with monkeypatch.context() as m:
        fails_once(m, container.support, "_change")
        with pytest.raises(ConnectionError):
            await do(client, ticket, "photos", **data_url())
    r = await client.get(f"{MINE}/{ticket['id']}/photos/0", headers=auth("customer"))
    assert r.status_code == 200, r.text
