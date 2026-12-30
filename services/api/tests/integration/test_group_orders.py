"""Group orders with split bill end to end: joining, everyone's items, one order, shares paid by card,
the host paying the rest, expiry refunds, refunds split between payers, host-pays mode and the rules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from conftest import ADDRESS, auth, idem
from gudmeal_api.domain.models import CustomerProfile
from gudmeal_api.ledger.tables import PaymentRecord

JOLLOF = {
    "item_id": "jj-party-jollof",
    "quantity": 1,
    "selections": [{"group_id": "r-jollof-junction-protein", "choice_ids": ["chicken"]}],
}
DRINK = {"item_id": "r-jollof-junction-drink-0", "quantity": 2}


async def create(client, who: str = "customer", **body) -> dict:
    payload = {
        "restaurant_id": "r-jollof-junction",
        "fulfillment": "delivery",
        "delivery_address": ADDRESS,
        "split_mode": "each",
        **body,
    }
    r = await client.post("/v1/group-orders", json=payload, headers=auth(who))
    assert r.status_code == 201, r.text
    return r.json()


async def join(client, code: str, who: str, **more) -> dict:
    r = await client.post("/v1/group-orders/join", json={"code": code, **more}, headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def add(client, gid: str, who: str, *lines: dict) -> dict:
    r = await client.put(f"/v1/group-orders/{gid}/lines", json={"lines": list(lines)}, headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def view(client, gid: str, who: str = "customer") -> dict:
    r = await client.get(f"/v1/group-orders/{gid}", headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def place(client, gid: str, who: str = "customer", **body) -> dict:
    r = await client.post(f"/v1/group-orders/{gid}/checkout", json=body, headers={**auth(who), **idem()})
    assert r.status_code == 201, r.text
    return r.json()


async def pay(client, gid: str, who: str, provider: str | None = None, *, rest: bool = False):
    body: dict = {"cover_rest": rest}
    if provider:
        body["provider"] = provider
    return await client.post(f"/v1/group-orders/{gid}/pay", json=body, headers={**auth(who), **idem()})


async def card(client, response) -> None:
    assert response.status_code == 200, response.text
    ref = response.json()["payment"]["reference"]
    r = await client.post(f"/v1/dev/sandbox-checkout/{ref}/complete?outcome=success")
    assert r.status_code == 303


async def three_friends(client) -> dict:
    g = await create(client)
    await join(client, g["code"].lower(), "customer2")
    await join(client, g["code"], "customer3")
    await add(client, g["id"], "customer", JOLLOF)
    await add(client, g["id"], "customer2", DRINK)
    await add(client, g["id"], "customer3", {**JOLLOF, "quantity": 2}, DRINK)
    return g


async def test_split_bill_end_to_end(flow, client, container):
    g = await create(client)
    assert g["is_host"] and g["status"] == "open" and len(g["code"]) == 6
    joined = await join(client, g["code"].lower(), "customer2")
    assert joined["is_host"] is False and [m["name"] for m in joined["members"]] == ["Ada", "Bayo"]
    await join(client, g["code"], "customer2")  # joining twice changes nothing
    await join(client, g["code"], "customer3")
    assert (await client.get(f"/v1/group-orders/{g['id']}", headers=auth("finance"))).status_code == 404

    await add(client, g["id"], "customer", JOLLOF)
    await add(client, g["id"], "customer2", DRINK)
    v = await add(client, g["id"], "customer3", {**JOLLOF, "quantity": 2}, DRINK)
    assert {m["name"]: m["items"] for m in v["members"]} == {"Ada": 1, "Bayo": 2, "Chika": 4}
    assert v["estimated_items_kobo"] == sum(ln["line_total_kobo"] for ln in v["lines"]) > 0
    r = await client.put(
        f"/v1/group-orders/{g['id']}/lines",
        json={"lines": [{"item_id": "nope", "quantity": 1}]},
        headers=auth("customer2"),
    )
    assert r.status_code == 409  # not on this store's menu; Bayo's drinks stay
    assert {m["name"]: m["items"] for m in (await view(client, g["id"]))["members"]}["Bayo"] == 2
    mine = await client.get("/v1/group-orders", headers=auth("customer3"))
    assert [x["id"] for x in mine.json()] == [g["id"]]

    assert (
        await client.post(f"/v1/group-orders/{g['id']}/lock", headers=auth("customer2"))
    ).status_code == 403
    locked = (await client.post(f"/v1/group-orders/{g['id']}/lock", headers=auth("customer"))).json()
    assert locked["status"] == "locked"
    r = await client.put(
        f"/v1/group-orders/{g['id']}/lines", json={"lines": [DRINK]}, headers=auth("customer2")
    )
    assert r.status_code == 409 and "locked" in r.json()["error"]["message"]
    r = await client.post(
        f"/v1/group-orders/{g['id']}/checkout", json={}, headers={**auth("customer2"), **idem()}
    )
    assert r.status_code == 403

    placed = await place(client, g["id"])
    order = placed["order"]
    assert placed["status"] == "ordered" and order["status"] == "pending_payment"
    shares = {s["name"]: s for s in placed["shares"]}
    assert sum(s["amount_kobo"] for s in shares.values()) == order["total_kobo"] == placed["total_kobo"]
    assert shares["Chika"]["amount_kobo"] > shares["Ada"]["amount_kobo"]
    assert sum(s["items_kobo"] for s in shares.values()) == order["breakdown"]["subtotal_kobo"]
    notes = await container.repos.notifications.find(where=[("recipient_uid", "==", "cust-2")], limit=20)
    assert "Pay your share" in [n.title for n in notes]

    r = await client.post(
        f"/v1/orders/{order['id']}/checkout", json={}, headers={**auth("customer"), **idem()}
    )
    assert r.status_code == 409 and "own share" in r.json()["error"]["message"]
    r = await pay(client, g["id"], "customer2", "wallet")
    assert r.status_code == 422 and "Please update the app" in r.json()["error"]["message"]
    await card(client, await pay(client, g["id"], "customer2"))
    assert (await view(client, g["id"], "customer2"))["my_share"]["status"] == "paid"
    r = await pay(client, g["id"], "customer2")
    assert r.status_code == 422 and "already paid" in r.json()["error"]["message"]

    await card(client, await pay(client, g["id"], "customer3"))
    middle = await view(client, g["id"])
    assert middle["remaining_kobo"] == shares["Ada"]["amount_kobo"] and middle["can_pay"] is True
    assert middle["order"]["status"] == "pending_payment"

    await card(client, await pay(client, g["id"], "customer"))
    final = await view(client, g["id"], "customer3")
    assert final["remaining_kobo"] == 0 and final["order"]["status"] == "submitted_to_restaurant"
    assert final["order"]["progress"] == {"step": 1, "total_steps": 5, "label": "Sent to restaurant"}
    assert final["order"]["estimated_delivery_at"]  # every friend sees when it comes
    paid = await flow.get(order["id"])
    assert paid["payment"]["provider"] == "group" and paid["payment"]["status"] == "paid"
    payments = await container.payments.group_share_payments(order["id"])
    assert sorted(p["customer_id"] for p in payments) == ["cust-1", "cust-2", "cust-3"]
    assert sum(p["amount_kobo"] for p in payments) == order["total_kobo"]

    # Completed: every payer earns Yummy points on what they paid.
    await flow.deliver(order["id"])
    for who, name in (("customer", "Ada"), ("customer2", "Bayo"), ("customer3", "Chika")):
        points = (await client.get("/v1/rewards", headers=auth(who))).json()["points"]
        assert points == shares[name]["amount_kobo"] // 10_000


async def test_a_friend_is_warned_of_what_they_are_allergic_to(client, container):
    """From what they told us in their own account. It is nobody else's business in the group."""
    await container.repos.customers.save(CustomerProfile(uid="cust-2", allergens=["egg"]))
    g = await create(client)
    await join(client, g["code"], "customer2")
    moimoi = {"item_id": "jj-moimoi", "quantity": 1}  # lists egg
    host = await add(client, g["id"], "customer", moimoi)
    assert [ln["allergies"] for ln in host["lines"]] == [[]]
    friend = await add(client, g["id"], "customer2", moimoi, DRINK)
    assert [(ln["member"], ln["allergies"]) for ln in friend["lines"]] == [
        ("Ada", []),
        ("Bayo", ["egg"]),
        ("Bayo", []),
    ]
    assert all(ln["allergies"] == [] for ln in (await view(client, g["id"]))["lines"])


async def test_unpaid_shares_expire_and_paid_shares_come_back(client, container):
    g = await create(client)
    await join(client, g["code"], "customer2")
    await add(client, g["id"], "customer", JOLLOF)
    await add(client, g["id"], "customer2", DRINK)
    placed = await place(client, g["id"])
    order_id = placed["order"]["id"]
    await card(client, await pay(client, g["id"], "customer2"))
    started = await pay(client, g["id"], "customer")  # Ada opens the card page but doesn't finish in time
    assert started.status_code == 200

    await container.orders.expire_unpaid({"order_id": order_id})
    v = await view(client, g["id"])
    assert v["status"] == "cancelled" and v["order"]["status"] == "cancelled"
    bayo_share = next(s for s in placed["shares"] if s["name"] == "Bayo")["amount_kobo"]
    assert [r["amount_kobo"] for r in container.sandbox.refunds] == [bayo_share]  # Bayo has his money back
    titles = [
        n.title
        for n in await container.repos.notifications.find(where=[("recipient_uid", "==", "cust-2")], limit=50)
    ]
    assert "Group order cancelled" in titles
    before = len(container.notifier.sent)
    [event] = [p for topic, p in container.emitter.bus.published if topic == "order.cancelled"]
    await container.handlers.dispatch("order.cancelled", event)  # events may come twice
    assert len(container.notifier.sent) == before

    # Ada's card payment lands after the cancellation: it is refunded automatically.
    ref = started.json()["payment"]["reference"]
    await client.post(f"/v1/dev/sandbox-checkout/{ref}/complete?outcome=success")
    refunds = (await client.get("/v1/admin/refunds", headers=auth("finance"))).json()
    by_payer = {r["amount_kobo"]: r for r in refunds if r["order_id"] == order_id}
    mine = next(s for s in placed["shares"] if s["name"] == "Ada")["amount_kobo"]
    assert by_payer[mine]["status"] == "succeeded" and len(by_payer) == 2


async def test_host_pays_the_rest_and_a_late_share_payment_is_refunded(flow, client):
    g = await three_friends(client)
    placed = await place(client, g["id"])
    bayo_card = await pay(client, g["id"], "customer2")  # Bayo starts paying...
    ada_card = await pay(client, g["id"], "customer", rest=True)  # ...but Ada pays everything first
    assert ada_card.json()["payment"]["amount_kobo"] == placed["total_kobo"]
    await card(client, ada_card)
    v = await view(client, g["id"], "customer2")
    assert v["remaining_kobo"] == 0 and v["order"]["status"] == "submitted_to_restaurant"
    assert {s["name"]: s["paid_by_host"] for s in v["shares"]} == {"Ada": False, "Bayo": True, "Chika": True}
    r = await pay(client, g["id"], "customer3")
    assert r.status_code == 409 and "no longer waiting" in r.json()["error"]["message"]

    await card(client, bayo_card)  # Bayo finishes paying: his money goes straight back
    bayo_share = next(s for s in placed["shares"] if s["name"] == "Bayo")["amount_kobo"]
    refunds = (await client.get("/v1/admin/refunds", headers=auth("finance"))).json()
    assert [(r["amount_kobo"], r["status"]) for r in refunds] == [(bayo_share, "succeeded")]
    assert (await flow.get(placed["order"]["id"]))["status"] == "submitted_to_restaurant"


async def test_refunding_a_paid_group_order_pays_each_person_back(flow, client, container):
    g = await create(client)
    await join(client, g["code"], "customer2")
    await add(client, g["id"], "customer", JOLLOF)
    await add(client, g["id"], "customer2", DRINK)
    placed = await place(client, g["id"])
    for who in ("customer", "customer2"):
        await card(client, await pay(client, g["id"], who))
    order_id = placed["order"]["id"]
    r = await client.post(
        f"/v1/partner/restaurants/r-jollof-junction/orders/{order_id}/reject",
        json={"reason": "Out of jollof"},
        headers=auth("owner"),
    )
    assert r.status_code == 200, r.text
    final = await flow.get(order_id)
    assert final["status"] == "refunded" and final["refund_total_kobo"] == placed["total_kobo"]
    back = sorted(r["amount_kobo"] for r in container.sandbox.refunds)
    assert back == sorted(s["amount_kobo"] for s in placed["shares"])
    ledger = (await client.get("/v1/admin/ledger", headers=auth("finance"))).json()["trial_balance"]
    assert ledger["debits_kobo"] == ledger["credits_kobo"]


async def test_host_pays_mode(flow, client):
    g = await create(client, split_mode="host")
    await join(client, g["code"], "customer2")
    await add(client, g["id"], "customer", JOLLOF)
    await add(client, g["id"], "customer2", DRINK)
    placed = await place(client, g["id"])
    assert placed["order"]["status"] == "draft" and placed["can_pay"] is False
    r = await pay(client, g["id"], "customer2")
    assert r.status_code == 409 and "Ada is paying" in r.json()["error"]["message"]
    r = await client.post(
        f"/v1/orders/{placed['order']['id']}/checkout", json={}, headers={**auth("customer"), **idem()}
    )
    assert r.status_code == 200, r.text
    await client.post(f"/v1/dev/sandbox-checkout/{r.json()['reference']}/complete?outcome=success")
    await flow.deliver(placed["order"]["id"])
    host_points = (await client.get("/v1/rewards", headers=auth("customer"))).json()["points"]
    assert host_points == placed["total_kobo"] // 10_000
    assert (await client.get("/v1/rewards", headers=auth("customer2"))).json()["points"] == 0


async def test_a_delivery_group_needs_a_number_the_rider_can_call_before_friends_join(client):
    """Found out at checkout, after everyone had chosen, it could not be put right: the order was refused."""
    no_phone = {k: v for k, v in ADDRESS.items() if k != "contact_phone"}
    body = {"restaurant_id": "r-jollof-junction", "fulfillment": "delivery", "split_mode": "each"}
    for address in (no_phone, {**no_phone, "contact_phone": "123"}):
        r = await client.post(
            "/v1/group-orders", json={**body, "delivery_address": address}, headers=auth("customer2")
        )
        assert r.status_code == 422, r.text
        assert r.json()["error"]["details"] == {"field": "contact_phone"}
    r = await client.post(
        "/v1/group-orders", json={**body, "fulfillment": "pickup"}, headers=auth("customer2")
    )
    assert r.status_code == 201, r.text  # nobody rides to a pickup
    g = await create(client, "customer2", delivery_address={**no_phone, "contact_phone": "+2348031234567"})
    await add(client, g["id"], "customer2", JOLLOF)
    placed = await place(client, g["id"], "customer2")
    assert placed["order"]["status"] == "pending_payment"


async def test_friends_read_the_name_that_a_guest_typed(client):
    """An account without a name was "Host" or "Guest" for everybody, however many of them there were."""
    g = await create(client, name="  Ada   from work ")
    await join(client, g["code"], "customer2", name="Bayo B.")
    g = await join(client, g["code"], "customer3")  # their account has a name
    assert [m["name"] for m in g["members"]] == ["Ada from work", "Bayo B.", "Chika"]
    r = await client.post(
        "/v1/group-orders/join", json={"code": g["code"], "name": "<b>Bayo</b>"}, headers=auth("rider1")
    )
    assert r.status_code == 422, r.text


async def test_a_group_starts_only_in_a_way_that_its_shop_offers(client, container):
    """At checkout, after everyone had chosen, it could not be put right: a group can't change from pickup to delivery."""
    await container.repos.restaurants.update("r-jollof-junction", {"supports_pickup": False})
    pickup = {"restaurant_id": "r-jollof-junction", "fulfillment": "pickup"}
    r = await client.post("/v1/group-orders", json=pickup, headers=auth("customer"))
    assert r.status_code == 409 and "does not offer pickup" in r.json()["error"]["message"], r.text
    assert (await create(client))["fulfillment"] == "delivery"


async def test_group_rules(client, container):
    r = await client.post(
        "/v1/group-orders",
        json={"restaurant_id": "r-jollof-junction", "fulfillment": "delivery"},
        headers=auth("customer"),
    )
    assert r.status_code == 422 and "address" in r.json()["error"]["message"]
    r = await client.post(
        "/v1/group-orders", json={"restaurant_id": "nope", "fulfillment": "pickup"}, headers=auth("customer")
    )
    assert r.status_code == 404

    cfg = (await client.get("/v1/admin/config/growth", headers=auth("admin"))).json()
    await client.put("/v1/admin/config/growth", json={**cfg, "group_max_members": 2}, headers=auth("admin"))
    g = await create(client)
    await join(client, g["code"], "customer2")
    r = await client.post("/v1/group-orders/join", json={"code": g["code"]}, headers=auth("customer3"))
    assert r.status_code == 422 and "full" in r.json()["error"]["message"]
    for code, status in (("12", 422), ("AAAAAA", 404)):
        r = await client.post(
            "/v1/group-orders/join", json={"code": code.ljust(6, "!")}, headers=auth("customer3")
        )
        assert r.status_code == status, r.text

    # Leaving and removing members; the host can't leave.
    await add(client, g["id"], "customer2", DRINK)
    r = await client.delete(f"/v1/group-orders/{g['id']}/members/cust-1", headers=auth("customer2"))
    assert r.status_code == 403
    r = await client.delete(f"/v1/group-orders/{g['id']}/members/cust-1", headers=auth("customer"))
    assert r.status_code == 422
    r = await client.delete(f"/v1/group-orders/{g['id']}/members/cust-2", headers=auth("customer2"))
    assert r.status_code == 200 and r.json() == {"left": True}
    v = await view(client, g["id"])
    assert [m["name"] for m in v["members"]] == ["Ada"] and v["lines"] == []
    r = await client.post(
        f"/v1/group-orders/{g['id']}/checkout", json={}, headers={**auth("customer"), **idem()}
    )
    assert r.status_code == 422 and "Add some items" in r.json()["error"]["message"]

    # Settings, expiry, cancelling, and the limit on open group orders.
    s = await client.put(
        f"/v1/group-orders/{g['id']}/settings", json={"split_mode": "host"}, headers=auth("customer")
    )
    assert s.json()["split_mode"] == "host"
    await container.repos.group_orders.update(
        g["id"], {"expires_at": datetime.now(UTC) - timedelta(minutes=1)}
    )
    assert (await view(client, g["id"]))["status"] == "expired"
    r = await client.post("/v1/group-orders/join", json={"code": g["code"]}, headers=auth("customer3"))
    assert r.status_code == 409 and "expired" in r.json()["error"]["message"]
    others = [await create(client) for _ in range(3)]
    r = await client.post(
        "/v1/group-orders",
        json={"restaurant_id": "r-jollof-junction", "fulfillment": "pickup"},
        headers=auth("customer"),
    )
    assert r.status_code == 422 and "already have open group orders" in r.json()["error"]["message"]
    cancelled = (
        await client.post(f"/v1/group-orders/{others[0]['id']}/cancel", headers=auth("customer"))
    ).json()
    assert cancelled["status"] == "cancelled"
    assert (await create(client, fulfillment="pickup", delivery_address=None))["fulfillment"] == "pickup"


async def paid_up(client) -> dict:
    """Three friends, each with their own share paid by card; the order is with the shop."""
    g = await three_friends(client)
    placed = await place(client, g["id"])
    for who in ("customer2", "customer3", "customer"):
        await card(client, await pay(client, g["id"], who))
    return placed


async def test_a_share_event_that_comes_twice_refunds_nobody(client, container):
    """Pub/Sub may send an event again: the last share is paid, the order is with the shop, and then it comes once more.
    That looked like a payment that was too late, and the whole share went back although the food was on its way."""
    order_id = (await paid_up(client))["order"]["id"]
    events = [p for topic, p in container.emitter.bus.published if topic == "group_share.paid"]
    assert len(events) == 3
    for event in events:
        await container.handlers.dispatch("group_share.paid", event)
    payments = await container.payments.group_share_payments(order_id)
    assert len(payments) == 3 and all(p["refunded_kobo"] == 0 for p in payments)
    assert (await container.repos.orders.get(order_id)).status == "submitted_to_restaurant"


@pytest.mark.parametrize("known", [True, False])
async def test_a_delivered_group_order_keeps_its_money(flow, client, container, known):
    """The sweep looks for money that came in late: paid in the last three days for a page that was opened before. Each share
    has a reference of its own, which is not the order's, and is no second payment for it."""
    g = await three_friends(client)
    order_id = (await place(client, g["id"]))["order"]["id"]
    for who in ("customer", "customer2", "customer3"):
        await card(client, await pay(client, g["id"], who))
    assert (await flow.deliver(order_id))["status"] == "completed"
    await flow.later(order_id, days=3)
    if not known:  # one from the version before, which did not write it down
        await container.repos.orders.update(order_id, {"paid_by_shares": False})
    line = datetime.now(UTC) - timedelta(days=3)
    async with container.db.transaction() as s:
        for row in await s.scalars(select(PaymentRecord).where(PaymentRecord.order_id == order_id)):
            row.created_at = line - timedelta(minutes=3)
            row.paid_at = row.updated_at = line + timedelta(minutes=3)
    swept = await flow.sweep()
    assert swept["late_payments_refunded"] == 0 and container.sandbox.refunds == []
    assert (await flow.doc(order_id)).status == "completed"


async def test_everybody_hears_once_that_all_have_paid(client, container, monkeypatch):
    """The server stopped after the last share was taken and before anybody heard of it; then the event came again."""

    async def stopped(*_args) -> None:
        raise RuntimeError("the server stopped here")

    g = await three_friends(client)
    order_id = (await place(client, g["id"]))["order"]["id"]
    for who in ("customer2", "customer"):
        await card(client, await pay(client, g["id"], who))
    r = await pay(client, g["id"], "customer3")
    with monkeypatch.context() as m:
        m.setattr(container.groups, "_tell_all_paid", stopped)
        await card(client, r)
    assert (await container.repos.orders.get(order_id)).status == "submitted_to_restaurant"
    events = [p for topic, p in container.emitter.bus.published if topic == "group_share.paid"]
    for _ in range(2):
        for event in events:
            await container.handlers.dispatch("group_share.paid", event)
    told = [n.recipient_uid for n in container.notifier.sent if n.title == "Everyone has paid"]
    assert sorted(told) == ["cust-1", "cust-2", "cust-3"]
    assert not [n for n in container.notifier.sent if n.title == "Payment received" and n.kind == "order"]


async def test_everybody_hears_when_a_paid_group_order_is_called_off(client, container):
    placed = await paid_up(client)
    order_id = placed["order"]["id"]
    r = await client.post(
        f"/v1/partner/restaurants/r-jollof-junction/orders/{order_id}/reject",
        json={"reason": "Out of rice"},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text
    told = {n.recipient_uid: n for n in container.notifier.sent if n.title == "Group order called off"}
    assert set(told) == {"cust-2", "cust-3"}  # the host hears about their order
    assert "is being refunded" in told["cust-2"].body and "Jollof Junction" in told["cust-2"].body
    # The same event once more tells nobody again, and pays nobody twice.
    before = len(container.notifier.sent)
    [event] = [p for topic, p in container.emitter.bus.published if topic == "order.refund_pending"]
    await container.handlers.dispatch("order.refund_pending", event)
    assert len(container.notifier.sent) == before
    payments = await container.payments.group_share_payments(order_id)
    assert len(payments) == 3 and all(p["refunded_kobo"] == p["amount_kobo"] for p in payments)


async def test_nobody_changes_their_food_while_the_host_places_the_order(client, container, monkeypatch):
    g = await three_friends(client)
    real, said = container.quotes.create_quote, []

    async def slow(principal, req):
        quote = await real(principal, req)
        url = f"/v1/group-orders/{g['id']}"
        said.append(
            await client.put(f"{url}/lines", json={"lines": [DRINK, JOLLOF]}, headers=auth("customer2"))
        )
        said.append(await client.delete(f"{url}/members/cust-3", headers=auth("customer3")))
        return quote

    monkeypatch.setattr(container.quotes, "create_quote", slow)
    order_id = (await place(client, g["id"]))["order"]["id"]
    late, left = said
    assert late.status_code == 409 and "locked" in late.json()["error"]["message"]
    assert left.status_code == 200, left.text
    now = await view(client, g["id"], "customer3")  # they left too late: their food is ordered
    ordered = (await container.repos.orders.get(order_id)).lines
    assert [(ln["member_uid"], ln["name"], ln["quantity"]) for ln in now["lines"]] == [
        (ln.member_uid, ln.name, ln.quantity) for ln in ordered
    ]
    assert now["my_share"]["status"] == "unpaid"


async def test_an_order_that_could_not_be_placed_leaves_the_group_as_it_was(client, container):
    g = await three_friends(client)
    for status in ("open", "locked"):
        if status == "locked":
            await client.post(f"/v1/group-orders/{g['id']}/lock", headers=auth("customer"))
        r = await client.post(
            f"/v1/group-orders/{g['id']}/checkout",
            json={"voucher_code": "NO-SUCH-CODE"},
            headers={**auth("customer"), **idem()},
        )
        assert r.status_code in (404, 409, 422), r.text
        assert (await view(client, g["id"]))["status"] == status


async def test_a_refund_that_stopped_half_way_reaches_every_payer(client, container, monkeypatch):
    """The server was replaced when only the first payer's part was on record. The event comes again: the others got
    nothing, and nobody was told, because the same amount could not be divided a second time."""
    order_id = (await paid_up(client))["order"]["id"]
    recorded, real = [], container.payments._create_refund

    async def stops_after_one(*args, **part):
        if recorded:
            raise ConnectionError("the server is gone")
        recorded.append(part)
        return await real(*args, **part)

    with monkeypatch.context() as m:
        m.setattr(container.payments, "_create_refund", stops_after_one)
        await client.post(
            f"/v1/partner/restaurants/r-jollof-junction/orders/{order_id}/reject",
            json={"reason": "Out of rice"},
            headers=auth("kitchen"),
        )
    payments = await container.payments.group_share_payments(order_id)
    assert len(recorded) == 1 and not any(p["refunded_kobo"] for p in payments)
    [event] = [p for topic, p in container.emitter.bus.published if topic == "order.refund_pending"]
    for _ in range(2):
        await container.handlers.dispatch("order.refund_pending", event)
    payments = await container.payments.group_share_payments(order_id)
    assert len(payments) == 3 and all(p["refunded_kobo"] == p["amount_kobo"] for p in payments)
    assert (await container.repos.orders.get(order_id)).status == "refunded"
    told = [n.recipient_uid for n in container.notifier.sent if n.title == "Group order called off"]
    assert sorted(told) == ["cust-2", "cust-3"]


async def test_the_sweep_finishes_a_refund_that_reached_only_some_of_the_payers(
    client, container, monkeypatch
):
    """The same, with every repeat of the event lost too: one part on record is not the whole refund."""
    order_id = (await paid_up(client))["order"]["id"]
    parts, real = [], container.payments._create_refund

    async def stops_after_one(*args, **part):
        parts.append(part)
        if len(parts) > 1:
            raise ConnectionError("the server is gone")
        return await real(*args, **part)

    with monkeypatch.context() as m:
        m.setattr(container.payments, "_create_refund", stops_after_one)
        await client.post(
            f"/v1/partner/restaurants/r-jollof-junction/orders/{order_id}/reject",
            json={"reason": "Out of rice"},
            headers=auth("kitchen"),
        )
    now = timedelta(seconds=-60)
    assert (await container.orders.repair_lost_events(now))["refunds_restarted"] == 1
    payments = await container.payments.group_share_payments(order_id)
    assert len(payments) == 3 and all(p["refunded_kobo"] == p["amount_kobo"] for p in payments)
    assert (await container.repos.orders.get(order_id)).status == "refunded"
    assert (await container.orders.repair_lost_events(now))["refunds_restarted"] == 0


async def test_friends_who_have_eaten_are_not_told_that_it_is_not_coming(client, container):
    """Delivered, but the step after it got lost, so the refund still counts as one before the end."""
    order_id = (await paid_up(client))["order"]["id"]
    await container.repos.orders.update(order_id, {"delivered_at": datetime.now(UTC)})
    await container.groups.on_refund_pending(
        {"order_id": order_id, "event_id": "e1", "metadata": {"refund_stage": "before_completion"}}
    )
    assert not [n for n in container.notifier.sent if n.title == "Group order called off"]


async def test_the_shops_page_says_whether_friends_can_order_together(client):
    async def offered(shop: str) -> bool:
        return (await client.get(f"/v1/restaurants/{shop}")).json()["group_orders"]

    assert await offered("r-jollof-junction") is True
    shops = (await client.get("/v1/restaurants?vertical=grocery")).json()
    listed = shops["items"] if isinstance(shops, dict) else shops
    assert await offered(listed[0]["id"]) is False  # friends order together from restaurants and beauty shops
    cfg = (await client.get("/v1/admin/config/growth", headers=auth("admin"))).json()
    r = await client.put(
        "/v1/admin/config/growth", json={**cfg, "group_orders_enabled": False}, headers=auth("admin")
    )
    assert r.status_code == 200, r.text
    assert await offered("r-jollof-junction") is False
