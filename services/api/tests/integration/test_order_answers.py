"""What the customer's app and website read: buttons, words and times come from the server (ADR-0040)."""

from conftest import ADDRESS, PRINCIPALS, auth, idem
from gudmeal_api.api.serializers import rider_view
from gudmeal_api.domain.order_state import OrderStatus

SHOP = "/v1/partner/restaurants/r-jollof-junction/orders"
HIDDEN = (
    "settlement",
    "assignment_id",
    "dispatch_attempts",
    "search_since",
    "cancellation_reason",
    "cancelled_by",
    "rider_phone",
    "told_delivery_at",
    "paid_by_shares",
)


async def test_the_buttons_follow_the_order(flow, client):
    order = await flow.order()
    assert order["actions"]["pay"] and order["actions"]["cancel"] and not order["actions"]["report_problem"]
    paid = await flow.paid_order()
    assert not paid["actions"]["pay"] and paid["actions"]["cancel"] and paid["actions"]["edit_instructions"]
    assert paid["cancel_note"] == "Free until the restaurant accepts."
    await flow.accept(paid["id"])
    seen = await flow.get(paid["id"])
    assert not seen["actions"]["cancel"] and "has started on it" in seen["cancel_note"]
    r = await client.post(f"/v1/orders/{paid['id']}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 409  # the server says the same as the button
    for field in HIDDEN:
        assert field not in seen, field


async def test_a_short_time_to_change_your_mind(flow, client):
    await flow.limits(cancellations={"free_minutes_after_accept": 5})
    order = await flow.paid_order()
    await flow.accept(order["id"])
    seen = await flow.get(order["id"])
    assert seen["actions"]["cancel"] and seen["cancel_note"].startswith("Free until ")
    await flow.later(order["id"], minutes=6)
    assert not (await flow.get(order["id"]))["actions"]["cancel"]
    r = await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 409


async def test_free_until_is_only_said_while_it_is_true(flow, client):
    await flow.limits(cancellations={"free_minutes_after_accept": 10})
    order = await flow.paid_order()
    await flow.accept(order["id"])
    assert (await flow.get(order["id"]))["cancel_note"].startswith("Free until ")
    await flow.take(order["id"])  # somebody rides there now
    seen = await flow.get(order["id"])
    assert not seen["actions"]["cancel"] and not seen["cancel_note"].startswith("Free until ")


async def test_cancelled_twice_because_the_first_answer_was_lost(flow, client):
    for paid in (False, True):
        order = await (flow.paid_order() if paid else flow.order())
        for _ in range(2):
            r = await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
            assert r.status_code == 200, r.text
    r = await client.get(f"/v1/orders/{order['id']}/refunds", headers=auth("customer"))
    assert len(r.json()["items"] if isinstance(r.json(), dict) else r.json()) == 1


async def test_the_riders_number_only_while_they_have_the_order(flow, client):
    order = await flow.paid_order()
    assert (await flow.get(order["id"]))["rider"] is None
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    seen = await flow.get(order["id"])
    assert seen["rider"]["phone"] and seen["rider"]["vehicle"]
    assert seen["progress"] == {"step": 2, "total_steps": 5, "label": "Preparing your food, rider on the way"}
    await flow.ready(order["id"])
    await flow.collect(order["id"], rider)
    code = (await flow.codes(order["id"]))["delivery_code"]
    await client.post(f"/v1/rider/deliveries/{order['id']}/deliver", json={"code": code}, headers=auth(rider))
    seen = await flow.get(order["id"])
    assert seen["status"] == "completed"
    assert seen["rider"]["name"] and seen["rider"]["phone"] is None
    assert seen["actions"]["review"] and seen["actions"]["reorder"] and seen["actions"]["not_received"]


async def test_instructions_can_change_until_it_arrives(flow, client, container):
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    path = f"/v1/orders/{order['id']}/instructions"
    r = await client.patch(
        path, json={"instructions": "Blue gate, call from the junction"}, headers=auth("customer")
    )
    assert r.status_code == 200, r.text
    assert r.json()["delivery_address"]["instructions"] == "Blue gate, call from the junction"
    assert r.json()["delivery_address"]["contact_phone"] == ADDRESS["contact_phone"]  # left out: unchanged
    assert flow.told(rider)[-1] == "New delivery instructions"
    job = (await client.get("/v1/rider/deliveries", headers=auth(rider))).json()[0]
    assert job["delivery_address"]["instructions"] == "Blue gate, call from the junction"
    r = await client.patch(path, json={"contact_phone": "123"}, headers=auth("customer"))
    assert r.status_code == 422
    assert (
        await client.patch(path, json={"instructions": "x"}, headers=auth("customer2"))
    ).status_code == 404
    await flow.ready(order["id"])
    await flow.collect(order["id"], rider)
    code = (await flow.codes(order["id"]))["delivery_code"]
    await client.post(f"/v1/rider/deliveries/{order['id']}/deliver", json={"code": code}, headers=auth(rider))
    r = await client.patch(path, json={"instructions": "Too late"}, headers=auth("customer"))
    assert r.status_code == 409


async def test_a_package_goes_to_the_number_that_was_changed(client, container):
    """The rider calls the number at the drop-off, not the one on the account."""
    from test_services_and_parcels import paid_parcel

    order = await paid_parcel(client)
    r = await client.patch(
        f"/v1/orders/{order['id']}/instructions",
        json={"contact_phone": "+234 (803) 555-0199", "instructions": "Ask at the gate"},
        headers=auth("customer"),
    )
    assert r.status_code == 200, r.text
    stored = await container.repos.orders.get(order["id"])
    job = rider_view(
        stored.model_copy(update={"status": OrderStatus.RIDER_ASSIGNED, "rider_id": "demo-rider-1"})
    )
    assert job["parcel"]["dropoff"]["phone"] == "+2348035550199"
    assert job["parcel"]["dropoff"]["instructions"] == "Ask at the gate"
    assert job["parcel"]["pickup"]["phone"] == order["parcel"]["pickup"]["phone"]

    # Whatever is typed, the order can still be read, and the rider has a number to call.
    for typed, kept in (
        ("", None),
        ("0803 55", None),
        ("call me", None),
        ("08035550123", "08035550123"),
        ("+234 (0) 803 5550124", "+2348035550124"),
        ("٠٨٠٣٥٥٥٠١٢٥", "08035550125"),
        ("²" * 12, None),
        ("1" * 20, "1" * 20),
    ):
        before = (await container.repos.orders.get(order["id"])).parcel.dropoff.phone
        r = await client.patch(
            f"/v1/orders/{order['id']}/instructions", json={"contact_phone": typed}, headers=auth("customer")
        )
        assert r.status_code == (200 if kept else 422), (typed, r.text)
        after = await container.repos.orders.get(order["id"])
        assert after.parcel.dropoff.phone == (kept or before), typed
        assert (await client.get(f"/v1/orders/{order['id']}", headers=auth("customer"))).status_code == 200


async def test_wrong_input_says_what_is_wrong(flow, client):
    order = await flow.paid_order()
    await flow.accept(order["id"])
    url = f"/v1/partner/restaurants/r-jollof-junction/orders/{order['id']}/more-time"

    async def said(body: dict) -> str:
        r = await client.post(url, json=body, headers=auth("kitchen"))
        assert r.status_code == 422
        return r.json()["error"]["message"]

    assert await said({"minutes": 0}) == "Please check minutes: it should be at least 1"
    assert await said({"minutes": "soon"}) == "Please check minutes: it should be a whole number"
    assert await said({}) == "Please fill in: minutes"
    maybe = f"/v1/orders/{order['id']}/changes/none"
    r = await client.post(maybe, json={"answer": "maybe"}, headers=auth("customer"))
    assert r.json()["error"]["message"] == "Please choose from the list: answer"

    async def refused(**body) -> str:
        r = await client.patch(
            "/v1/partner/restaurants/r-jollof-junction/settings", json=body, headers=auth("owner")
        )
        assert r.status_code == 422, r.text
        return r.json()["error"]["message"]

    monday = {"weekly": {"0": [{"open": "", "close": "22:00"}]}}
    assert await refused(opening_hours=monday) == "Please check the opening time"
    assert await refused(avg_prep_minutes=999) == (
        "Please check the preparation time in minutes: it should be at most 180"
    )
    both_off = await refused(supports_delivery=False, supports_pickup=False)
    assert both_off == "Keep delivery or pickup on. To stop orders for a while, pause your shop."


async def test_the_history_is_in_plain_words(flow, client):
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    events = (await client.get(f"/v1/orders/{order['id']}/events", headers=auth("customer"))).json()
    texts = [e["text"] for e in events]
    assert texts[:5] == [
        "You placed the order",
        "Waiting for your payment",
        "Payment received",
        "Sent to Jollof Junction",
        "Jollof Junction accepted your order",
    ]
    assert "Your order is ready" in texts and texts[-1] == "Completed"
    assert all(set(e) >= {"id", "at", "kind", "text", "to_status"} for e in events)
    assert "metadata" not in events[0] and "actor_id" not in events[0]
    ours = (await client.get(f"/v1/orders/{order['id']}/events", headers=auth("support"))).json()
    assert [e["text"] for e in ours if e["text"]] == texts
    assert all(e["kind"] in ("step", "note") and e["actor_id"] and "metadata" in e for e in ours)


async def test_somebody_on_the_team_orders_like_everybody_else(flow, client, container):
    """The owner tries the app with their own account: their order shows the customer's buttons there, and everything in
    the Command Centre."""
    order = await flow.order("customer2")
    await container.repos.orders.update(order["id"], {"customer_id": PRINCIPALS["admin"].uid})
    seen = (await client.get(f"/v1/orders/{order['id']}", headers=auth("admin"))).json()
    assert seen["audience"] == "customer" and "actions" in seen and "settlement" not in seen
    full = (await client.get(f"/v1/admin/orders/{order['id']}", headers=auth("admin"))).json()["order"]
    assert full["audience"] == "staff" and "settlement" in full


async def test_who_pays_a_group_order(client, container):
    """The host pays the whole order on its own page; when everybody pays their share, nobody pays it there."""
    for split, pays in (("host", True), ("each", False)):
        r = await client.post(
            "/v1/group-orders",
            json={
                "restaurant_id": "r-jollof-junction",
                "fulfillment": "delivery",
                "delivery_address": ADDRESS,
                "split_mode": split,
            },
            headers={**auth("customer"), **idem()},
        )
        assert r.status_code == 201, r.text
        group = r.json()
        r = await client.put(
            f"/v1/group-orders/{group['id']}/lines",
            json={"lines": [{"item_id": "jj-dodo", "quantity": 2}]},
            headers=auth("customer"),
        )
        assert r.status_code == 200, r.text
        r = await client.post(
            f"/v1/group-orders/{group['id']}/checkout", json={}, headers={**auth("customer"), **idem()}
        )
        assert r.status_code in (200, 201), r.text
        order = await client.get(f"/v1/orders/{r.json()['order']['id']}", headers=auth("customer"))
        assert order.json()["actions"]["pay"] is pays, split
