"""The order watch: orders that are stuck or late are noticed, people are told, and the team gets an alert that ends by
itself (ADR-0040)."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from test_payments_and_refunds import checkout
from test_services_and_parcels import paid_parcel

from conftest import PRINCIPALS, auth, idem, who_is
from gudmeal_api.ledger.tables import PaymentRecord
from gudmeal_api.payments.base import ProviderOutcomeUnknown

SHOP = "/v1/partner/restaurants/r-jollof-junction/orders"
WATCH = "/internal/tasks/watch-order"


async def nobody_online(container) -> None:
    for name, p in PRINCIPALS.items():
        if name.startswith("rider"):
            await container.repos.riders.update(p.uid, {"is_online": False, "last_location_at": None})


async def online(container, uid: str) -> None:
    await container.repos.riders.update(uid, {"is_online": True, "last_location_at": datetime.now(UTC)})


async def test_a_shop_that_does_not_answer(flow, container):
    order = await flow.paid_order()
    _, about, delay = next(t for t in container.tasks.tasks if t[0] == WATCH)
    assert about == {"order_id": order["id"]}
    assert 239 <= delay <= 242  # half of the eight minutes it has
    await container.tasks.run_all(WATCH)
    assert await flow.alerts() == {}  # nothing is wrong yet
    await flow.later(order["id"], minutes=6)
    assert (await flow.sweep())["alerts_opened"] == 1
    alert = (await flow.alerts())["not_accepted"]
    assert alert["title"] == "A shop has not answered" and alert["order_code"] == order["short_code"]
    # Half of its minutes are gone, and after the others the order is refunded: this is not one that can wait.
    assert alert["shop"]["name"] == "Jollof Junction" and alert["priority"] == "high"
    assert flow.told("owner").count("An order is waiting for you") == 1
    await flow.sweep()
    assert flow.told("owner").count("An order is waiting for you") == 1  # once
    # The shop accepts: the alert ends by itself, and says why.
    await flow.accept(order["id"])
    assert (await flow.sweep())["alerts_ended"] == 1
    assert "not_accepted" not in await flow.alerts()
    detail = (await flow.client.get(f"/v1/admin/orders/{order['id']}", headers=auth("support"))).json()
    old = next(a for a in detail["alerts"] if a["rule"] == "not_accepted")
    assert old["resolution"] == "Ended by itself: Jollof Junction accepted it"


async def test_no_rider_is_found(flow, client, container):
    """The customer hears that we keep looking, then that they may cancel; the team can choose a rider."""
    await nobody_online(container)
    order = await flow.paid_order()
    await flow.accept(order["id"])
    await flow.sweep()
    assert "no_rider" not in await flow.alerts()
    await flow.later(order["id"], minutes=11)
    await flow.sweep()
    alert = (await flow.alerts())["no_rider"]
    assert "Operations can choose a rider" in alert["text"]  # support reads it as well, and can't
    assert flow.told("customer").count("Still looking for a rider") == 1
    seen = await flow.get(order["id"])
    assert seen["waiting"]["text"] == "We are still looking for a rider." and not seen["actions"]["cancel"]
    await flow.later(order["id"], minutes=20)
    for _ in range(2):
        await flow.sweep()
    seen = await flow.get(order["id"])
    assert "cancel and get all your money back" in seen["waiting"]["text"]
    assert seen["actions"]["cancel"] and flow.told("customer").count("Still no rider") == 1
    assert (await flow.alerts())["no_rider"]["priority"] == "urgent"  # nobody looked at it for 20 minutes
    overview = (await client.get("/v1/admin/overview", headers=auth("ops"))).json()
    assert overview["waiting_for_rider"][0]["code"] == order["short_code"]
    assert overview["alert_counts"]["urgent"] >= 1 and overview["active_by_status"]
    r = await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 200, r.text
    assert container.sandbox.refunds  # everything back
    await flow.sweep()
    assert "no_rider" not in await flow.alerts()


async def test_a_rider_is_found_after_all(flow, container):
    await nobody_online(container)
    order = await flow.paid_order()
    await flow.accept(order["id"])
    await flow.later(order["id"], minutes=31)
    await flow.sweep()
    assert (await flow.get(order["id"]))["actions"]["cancel"]
    await online(container, "demo-rider-1")
    await container.dispatch.sweep()
    await flow.take(order["id"])
    seen = await flow.get(order["id"])
    assert seen["waiting"] is None and not seen["actions"]["cancel"]
    await flow.sweep()
    assert "no_rider" not in await flow.alerts()


async def test_a_rider_who_does_not_come_is_replaced(flow, client, container):
    """They took the job and stay where they are: they are asked, and after some time another rider gets it."""
    order = await flow.paid_order()
    await flow.accept(order["id"])
    offer = await flow.offer(order["id"])
    now = datetime.now(UTC)
    away = {  # some kilometres from the shop
        "last_location": {"lat": 6.4900, "lng": 3.4000},
        "last_location_at": now,
        "heard_since": now - timedelta(hours=1),
    }
    await container.repos.assignments.update(offer.id, {"distance_to_restaurant_km": 6.0})
    first = await flow.take(order["id"])
    await flow.ready(order["id"])
    uid = PRINCIPALS[first].uid
    await container.repos.riders.update(uid, away)
    await flow.later(order["id"], minutes=26)
    await flow.sweep()
    assert (await flow.alerts())["rider_not_at_shop"]["rider"]["name"]
    assert flow.told(first).count("Are you on the way?") == 1
    assert (await flow.doc(order["id"])).rider_id == uid  # asked first
    await flow.later(order["id"], minutes=10)
    await container.repos.riders.update(uid, away | {"last_location_at": datetime.now(UTC)})
    await flow.sweep()
    doc = await flow.doc(order["id"])
    assert doc.rider_id is None and (await container.repos.riders.get(uid)).active_order_ids == []
    assert flow.told(first)[-1] == "Delivery given to another rider"
    assert "Finding another rider" in flow.told("customer")
    offer = await flow.offer(order["id"])
    assert offer is not None and offer.rider_id != uid


async def test_a_silent_rider_is_not_replaced_without_a_person(flow, container):
    """We do not know where they are: they may be at the shop with a dead phone. The team decides."""
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    await flow.ready(order["id"])
    uid = PRINCIPALS[rider].uid
    await container.repos.riders.update(uid, {"last_location_at": datetime.now(UTC) - timedelta(minutes=40)})
    await flow.later(order["id"], minutes=40)
    await flow.sweep()
    alerts = await flow.alerts()
    assert "rider_silent" in alerts and "rider_not_at_shop" in alerts
    assert "We can't see where you are" in flow.told(rider)
    assert (await flow.doc(order["id"])).rider_id == uid


async def test_late_food_and_a_late_delivery(flow, client):
    order = await flow.paid_order()
    await flow.accept(order["id"], minutes=10)
    promised = (await flow.get(order["id"]))["promised_delivery_at"]
    await flow.later(order["id"], minutes=25)
    await flow.sweep()
    alerts = await flow.alerts()
    assert alerts["prep_late"]["title"] == "An order is not ready in time"
    seen = await flow.get(order["id"])
    assert seen["estimated_delivery_at"] > promised or seen["late"]
    assert "It takes longer" in flow.told("customer")
    r = await client.get(f"{SHOP}?status=restaurant_accepted", headers=auth("kitchen"))
    assert all(o["late"] for o in r.json() if o["id"] == order["id"])
    await flow.later(order["id"], minutes=60)
    await flow.sweep()
    assert "delivery_late" in await flow.alerts()


async def test_nobody_reads_a_time_that_is_over(flow):
    """Before a late shop is a matter for the team, the customer already reads that it takes some minutes more."""
    order = await flow.paid_order(fulfillment="pickup")
    await flow.accept(order["id"], minutes=5)
    await flow.later(order["id"], minutes=11)
    await flow.sweep()
    assert "prep_late" not in await flow.alerts()
    assert (await flow.doc(order["id"])).estimated_delivery_at > datetime.now(UTC)
    # Once it is ready, that is when it was ready.
    await flow.ready(order["id"])
    await flow.later(order["id"], minutes=11)
    await flow.sweep()
    doc = await flow.doc(order["id"])
    assert abs(doc.estimated_delivery_at - doc.ready_at) < timedelta(minutes=2)


async def test_nobody_reads_a_time_that_is_over_on_the_way(flow, client):
    """A phone that has no connection for some minutes is not a matter for the team yet, but its rider's time passes."""
    order = await flow.paid_order()
    await flow.accept(order["id"], minutes=10)
    rider = await flow.take(order["id"])
    await flow.ready(order["id"])
    await flow.collect(order["id"], rider)
    left = (await flow.doc(order["id"])).estimated_delivery_at - datetime.now(UTC)
    await flow.later(order["id"], seconds=left.total_seconds() + 180)
    await flow.sweep()
    assert await flow.alerts() == {}
    assert (await flow.doc(order["id"])).estimated_delivery_at > datetime.now(UTC)
    # At the door it is another matter: they read that the rider is outside, however long it takes them to come.
    arrived = f"/v1/rider/deliveries/{order['id']}/arrived"
    r = await client.post(arrived, json={"where": "door"}, headers=auth(rider))
    assert r.status_code == 200, r.text
    told = flow.told("customer").count("It takes longer")
    await flow.later(order["id"], minutes=40)
    door = (await flow.doc(order["id"])).delivery_address.location
    r = await client.post(
        "/v1/rider/location", json={"lat": door.lat, "lng": door.lng, "accuracy_m": 10}, headers=auth(rider)
    )
    assert r.status_code == 204, r.text
    await flow.sweep()
    assert flow.told("customer").count("It takes longer") == told


async def test_somebody_takes_care_of_an_alert(flow, client):
    order = await flow.paid_order()
    await flow.later(order["id"], minutes=6)
    await flow.sweep()
    alert = (await flow.alerts())["not_accepted"]
    url = f"/v1/admin/alerts/{alert['id']}"
    r = await client.post(
        url, json={"status": "in_progress", "note": "Calling the shop"}, headers=auth("support")
    )
    assert r.status_code == 200 and r.json()["status"] == "in_progress"
    assert r.json()["notes"][-1]["text"] == "I'm on it. Calling the shop"
    r = await client.post(
        url, json={"status": "resolved", "note": "They have it now"}, headers=auth("support")
    )
    assert r.status_code == 200 and r.json()["resolution"] == "They have it now"
    await flow.sweep()  # still not accepted, but a person has dealt with it
    assert "not_accepted" not in await flow.alerts()
    assert (await client.post(url, json={"status": "resolved"}, headers=auth("support"))).status_code == 409


async def says(client, alert: dict, who: str = "support", **said: str) -> dict:
    r = await client.post(f"/v1/admin/alerts/{alert['id']}", json=said, headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def test_an_alert_that_somebody_took_and_left_stands_out_again(flow, client, container):
    """The banner is silent about what somebody is on. When they are called away, the order must not wait for ever."""
    await nobody_online(container)
    order_id = (await flow.paid_order())["id"]
    await flow.accept(order_id)
    await flow.ready(order_id)

    async def after(minutes: int) -> dict:
        await flow.later(order_id, minutes=minutes)
        await flow.sweep()
        return (await flow.alerts())["no_rider"]

    alert = await after(12)
    assert (alert["status"], alert["priority"]) == ("open", "normal")
    taken = await says(client, alert, status="in_progress")
    assert (taken["status"], taken["assigned_name"]) == ("in_progress", "Our team")
    assert (await after(20))["status"] == "in_progress"
    await says(
        client, alert, note="Two riders said no, asking a third"
    )  # a word from them: they are still on it
    assert (await after(20))["status"] == "in_progress"
    alert = await after(15)
    assert (alert["status"], alert["priority"], alert["assigned_name"]) == ("open", "urgent", None)
    left = "Our team took it, and nobody has written anything since: it waits again"
    assert alert["notes"][-1]["text"] == left
    assert len((await after(5))["notes"]) == len(alert["notes"])  # once
    # Somebody takes it once more, a rider comes, and it ends by itself.
    await says(client, alert, status="in_progress")
    await online(container, "demo-rider-1")
    await container.dispatch.sweep()
    await flow.take(order_id)
    await flow.sweep()
    assert "no_rider" not in await flow.alerts()


async def test_solved_is_no_solution_while_nothing_changes(flow, client, container):
    await nobody_online(container)
    order_id = (await flow.paid_order())["id"]
    await flow.accept(order_id)
    await flow.ready(order_id)
    await flow.later(order_id, minutes=12)
    await flow.sweep()
    await says(client, (await flow.alerts())["no_rider"], status="resolved", note="A rider is coming")
    await flow.later(order_id, minutes=25)
    await flow.sweep()
    assert "no_rider" not in await flow.alerts()  # our team knows more than we do, for a while
    await flow.later(order_id, minutes=10)
    await flow.sweep()
    alert = (await flow.alerts())["no_rider"]
    assert (alert["status"], alert["priority"], alert["resolution"]) == ("open", "urgent", None)
    assert [n["text"] for n in alert["notes"]] == ["Solved. A rider is coming", "It is still so"]


async def test_an_incident_that_nobody_looks_after_stands_out(client, container):
    """What the watch cannot see ends only when somebody says so. A day without a word, and it is asked for."""
    data = {"title": "Flood on Admiralty Way", "description": "Riders can't pass", "priority": "normal"}
    r = await client.post("/v1/admin/incidents", json=data, headers=auth("support"))
    assert r.status_code in (200, 201), r.text
    incident = r.json()

    async def after(hours: int) -> dict:
        alert = await container.repos.tickets.get(incident["id"])
        back = timedelta(hours=hours)
        earlier = {
            "created_at": alert.created_at - back,
            "notes": [n | {"at": n["at"] - back} for n in alert.notes],
        }
        await container.repos.tickets.update(alert.id, earlier)
        await container.watch.run()
        items = (await client.get("/v1/admin/alerts", headers=auth("support"))).json()["items"]
        return next(a for a in items if a["id"] == incident["id"])

    assert (await after(20))["priority"] == "normal"
    assert (await after(5))["priority"] == "high"
    await says(client, incident, status="in_progress")
    assert (await after(20))["status"] == "in_progress"
    alert = await after(5)
    assert (alert["status"], alert["priority"], alert["assigned_name"]) == ("open", "high", None)


async def test_an_order_under_review_is_not_forgotten(flow, client):
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    late = {"reason": "It is not here"}
    await client.post(f"/v1/orders/{order['id']}/dispute", json=late, headers=auth("customer"))
    await flow.later(order["id"], hours=3)
    await flow.sweep()
    assert "under_review" not in await flow.alerts()
    await flow.later(order["id"], hours=2)
    assert (await flow.sweep())["alerts_opened"] == 1
    alert = (await flow.alerts())["under_review"]
    assert alert["order_id"] == order["id"] and alert["priority"] == "high"
    assert (await flow.sweep())["alerts_opened"] == 0
    decided = {"to": "completed", "reason": "They found it at the gate"}
    r = await client.post(f"/v1/admin/orders/{order['id']}/transition", json=decided, headers=auth("ops"))
    assert r.status_code == 200, r.text
    assert (await flow.sweep())["alerts_ended"] == 1
    assert "under_review" not in await flow.alerts()


async def test_a_finished_order_that_the_books_refuse(flow, container):
    """Its parts do not add up. The shop and the rider saw nothing of their money, and only the log said why."""
    order = await flow.paid_order()
    parts = (await flow.doc(order["id"])).breakdown.model_dump(mode="json")
    wrong = parts | {"vat_kobo": parts["vat_kobo"] - 100}
    await container.repos.orders.update(order["id"], {"breakdown": wrong})
    await flow.deliver(order["id"])
    await flow.later(order["id"], minutes=50)
    await flow.sweep()
    assert "books_differ" not in await flow.alerts("finance")  # it is tried again first
    await flow.later(order["id"], minutes=20)
    await flow.sweep()
    alert = (await flow.alerts("finance"))["books_differ"]
    assert alert["title"] == "A finished order is not on the books" and alert["priority"] == "high"
    assert alert["order_id"] == order["id"] and "books_differ" not in await flow.alerts("support")
    assert (await flow.sweep())["alerts_opened"] == 0
    # Put right: the next round books it, and the alert ends by itself.
    await container.repos.orders.update(order["id"], {"breakdown": parts})
    done = await flow.sweep()
    assert (done["settled"], done["alerts_ended"]) == (1, 1)
    assert "books_differ" not in await flow.alerts("finance")


async def breaks(*_args, **_more):
    raise RuntimeError("something is in its way")


@pytest.mark.parametrize("what", ["food", "parcel"])
async def test_a_paid_order_that_the_server_cannot_send_on(flow, client, container, monkeypatch, what):
    """It tries again every few minutes. Whoever paid waited, and only the log said why."""
    real = container.orders.issue_codes
    monkeypatch.setattr(container.orders, "issue_codes", breaks)
    order = await (flow.paid_order() if what == "food" else paid_parcel(client))
    assert (await flow.doc(order["id"])).status == "paid"
    await flow.later(order["id"], minutes=9)
    await flow.sweep()
    assert "stuck" not in await flow.alerts()  # it is tried again first
    await flow.later(order["id"], minutes=2)
    assert (await flow.sweep())["alerts_opened"] == 1
    alert = (await flow.alerts())["stuck"]
    assert alert["order_id"] == order["id"] and alert["priority"] == "high"
    says = "Jollof Junction does not have it yet" if what == "food" else "no rider is looked for yet"
    assert says in alert["text"] and "stuck" not in await flow.alerts("finance")
    await flow.later(order["id"], minutes=20)
    assert (await flow.sweep())["alerts_opened"] == 0
    assert (await flow.alerts())["stuck"]["priority"] == "urgent"
    # Put right: the next round sends it on, and the alert ends by itself.
    monkeypatch.setattr(container.orders, "issue_codes", real)
    assert (await flow.sweep())["orders_sent_on"] == 1
    assert "stuck" not in await flow.alerts()
    detail = (await client.get(f"/v1/admin/orders/{order['id']}", headers=auth("support"))).json()
    old = next(a for a in detail["alerts"] if a["rule"] == "stuck")
    assert old["resolution"] == "Ended by itself: the order goes on"


async def test_an_order_for_later_is_not_stuck(flow, container):
    """It waits, paid, until its shop has to start."""
    order = await flow.paid_order()
    await container.repos.orders.update(
        order["id"], {"status": "paid", "release_at": datetime.now(UTC) + timedelta(hours=5)}
    )
    await flow.later(order["id"], hours=4)
    await flow.sweep()
    assert "stuck" not in await flow.alerts() and (await flow.doc(order["id"])).status == "paid"


async def test_a_delivered_order_that_the_server_cannot_finish(flow, client, container, monkeypatch):
    order = await flow.paid_order()
    with monkeypatch.context() as m:
        m.setattr(container.orders, "_completed", breaks)
        await flow.deliver(order["id"])
        assert (await flow.doc(order["id"])).status == "delivered"
        await flow.later(order["id"], minutes=14)
        await flow.sweep()
        assert "stuck" not in await flow.alerts()
        await flow.later(order["id"], minutes=2)
        await flow.sweep()
        alert = (await flow.alerts())["stuck"]
        assert alert["title"] == "A delivered order is not finished" and alert["order_id"] == order["id"]
        assert "Try to complete it on its page" in alert["text"]
    done = await flow.sweep()
    assert (done["deliveries"], (await flow.doc(order["id"])).status) == (1, "completed")
    assert "stuck" not in await flow.alerts()


async def test_a_delivery_that_the_phone_could_only_report_later(flow, client, container, monkeypatch):
    """It had no connection at the door. Nothing is stuck: we have only just heard of it."""
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    await flow.ready(order["id"])
    await flow.collect(order["id"], rider)
    await flow.later(order["id"], minutes=30)
    monkeypatch.setattr(container.orders, "_completed", breaks)
    tapped = datetime.now(UTC) - timedelta(minutes=20)
    code = (await flow.codes(order["id"]))["delivery_code"]
    r = await client.post(
        f"/v1/rider/deliveries/{order['id']}/deliver",
        json={"code": code, "at": tapped.isoformat()},
        headers=auth(rider),
    )
    assert r.status_code == 200, r.text
    doc = await flow.doc(order["id"])
    assert doc.status == "delivered" and abs(doc.delivered_at - tapped) < timedelta(seconds=1)
    await flow.sweep()
    assert "stuck" not in await flow.alerts()


async def test_a_refund_that_does_not_get_on_record(flow, client, container, monkeypatch):
    """The customer was told that the money goes back."""
    order = await flow.paid_order()
    with monkeypatch.context() as m:
        m.setattr(container.payments, "give_back", breaks)
        r = await client.post(
            f"/v1/orders/{order['id']}/cancel", json={"reason": "Changed my mind"}, headers=auth("customer")
        )
        assert r.status_code == 200, r.text
        await flow.later(order["id"], minutes=55)
        await flow.sweep()
        assert "books_differ" not in await flow.alerts("finance")
        await flow.later(order["id"], minutes=10)
        await flow.sweep()
        alert = (await flow.alerts("finance"))["books_differ"]
        assert alert["title"] == "A refund does not go on" and alert["order_id"] == order["id"]
        assert "books_differ" not in await flow.alerts("support")
        # What is in its way can be in the way of the look at it too.
        m.setattr(container.payments, "refund_on_record", breaks)
        await flow.sweep()
        assert "books_differ" in await flow.alerts("finance")
    await flow.sweep()
    assert "books_differ" not in await flow.alerts("finance")
    assert container.sandbox.refunds[0]["reference"] == order["payment_reference"]


async def test_money_for_a_cancelled_order_that_does_not_go_back(flow, client, container, monkeypatch):
    """Paid when its time was over. The alert stays as long as the money is here, however old the order gets."""
    order = await flow.order()
    ref = await checkout(client, order["id"])
    await flow.later(order["id"], minutes=40)
    await container.orders.expire_unpaid({"order_id": order["id"]})
    assert (await flow.doc(order["id"])).status == "cancelled"

    async def goes_by(**time) -> None:
        await flow.later(order["id"], **time)
        async with container.db.session() as s, s.begin():
            row = (await s.scalars(select(PaymentRecord).where(PaymentRecord.reference == ref))).one()
            row.updated_at -= timedelta(**time)

    with monkeypatch.context() as m:
        m.setattr(container.payments, "give_back", breaks)
        await client.post(f"/v1/dev/sandbox-checkout/{ref}/complete?outcome=success")
        await flow.sweep()
        assert "books_differ" not in await flow.alerts("finance")  # it came just now
        await goes_by(minutes=65)
        assert (await flow.sweep())["alerts_opened"] == 1
        alert = (await flow.alerts("finance"))["books_differ"]
        assert alert["title"] == "Money was not given back" and alert["order_id"] == order["id"]
        assert (
            "₦17,720 was paid" in alert["text"] and ", which was called off, and no refund" in alert["text"]
        )
        await goes_by(days=4)
        await flow.sweep()
        alert = (await flow.alerts("finance"))["books_differ"]
        assert (
            "The server tries again every few minutes" in alert["text"]
        )  # and it does, however long it takes
    assert (await flow.sweep())["late_payments_refunded"] == 1
    assert "books_differ" not in await flow.alerts("finance")
    assert container.sandbox.refunds[0]["reference"] == ref


async def test_a_transfer_that_arrives_days_after_the_order_was_called_off(
    flow, client, container, monkeypatch
):
    order = await flow.order()
    ref = await checkout(client, order["id"])
    await flow.later(order["id"], days=4)
    await container.orders.expire_unpaid({"order_id": order["id"]})

    async def goes_by(field: str, **time) -> None:
        async with container.db.session() as s, s.begin():
            row = (await s.scalars(select(PaymentRecord).where(PaymentRecord.reference == ref))).one()
            setattr(row, field, getattr(row, field) - timedelta(**time))

    await goes_by("created_at", days=4)
    with monkeypatch.context() as m:
        m.setattr(container.payments, "give_back", breaks)
        await client.post(f"/v1/dev/sandbox-checkout/{ref}/complete?outcome=success")
        await flow.later(order["id"], minutes=65)
        await goes_by("updated_at", minutes=65)
        await flow.sweep()
        assert (await flow.alerts("finance"))["books_differ"]["title"] == "Money was not given back"
    assert (await flow.sweep())["late_payments_refunded"] == 1
    assert container.sandbox.refunds[0]["reference"] == ref
    assert "books_differ" not in await flow.alerts("finance")


async def test_the_payment_provider_does_not_answer(flow, client, container, monkeypatch):
    """Whoever paid waits for an order that does not go on."""
    order = await flow.order()
    r = await client.post(
        f"/v1/orders/{order['id']}/checkout", json={}, headers={**auth("customer"), **idem()}
    )
    assert r.status_code == 200, r.text

    async def begun(minutes: int) -> None:
        async with container.db.session() as s, s.begin():
            at = datetime.now(UTC) - timedelta(minutes=minutes)
            await s.execute(update(PaymentRecord).values(created_at=at))

    async def ask_again() -> dict:
        r = await client.post(
            "/internal/jobs/reconcile-payments", headers={"X-Internal-Token": "test-internal-secret"}
        )
        assert r.status_code == 200, r.text
        return r.json()

    async def silent(_reference: str):
        raise ProviderOutcomeUnknown("Paystack did not answer")

    with monkeypatch.context() as m:
        m.setattr(container.sandbox, "verify", silent)
        nothing = {"checked": 0, "errors": 1, "unanswered": 0, "abandoned": 0}
        await begun(15)
        assert await ask_again() == nothing  # once can be a bad connection
        assert "books_differ" not in await flow.alerts("finance")
        await begun(25)
        for _ in range(2):
            assert await ask_again() == nothing | {"unanswered": 1}
        await flow.sweep()
        alert = (await flow.alerts("finance"))["books_differ"]
        assert alert["title"] == "The payment provider does not answer" and alert["priority"] == "high"
    assert (await ask_again())["checked"] == 1
    assert "books_differ" not in await flow.alerts("finance")


async def test_the_team_opens_an_incident(flow, client):
    r = await client.post(
        "/v1/admin/incidents",
        json={"title": "Flood in Lekki", "description": "Admiralty Way is closed", "priority": "high"},
        headers=auth("support"),
    )
    assert r.status_code == 201, r.text
    assert (await flow.alerts("ops"))["manual"]["title"] == "Flood in Lekki"
    await flow.sweep()
    assert "manual" in await flow.alerts()  # only a person closes it


async def test_alerts_are_for_those_who_can_act(flow, client):
    order = await flow.paid_order()
    await flow.later(order["id"], minutes=6)
    async with flow.c.db.session() as s, s.begin():
        await s.execute(update(PaymentRecord).values(status="flagged"))
    await flow.sweep()
    assert set(await flow.alerts("support")) == {"not_accepted"}
    assert set(await flow.alerts("finance")) == {"payment_check"}
    assert set(await flow.alerts("admin")) == {"not_accepted", "payment_check"}
    for who in ("customer", "owner", "rider1", "marketing"):
        assert (await client.get("/v1/admin/alerts", headers=auth(who))).status_code == 403, who
    money = (await flow.alerts("finance"))["payment_check"]
    r = await client.post(
        f"/v1/admin/alerts/{money['id']}", json={"status": "resolved"}, headers=auth("support")
    )
    assert r.status_code == 403


async def test_alerts_do_not_mix_with_customers_requests(flow, client):
    order = await flow.paid_order()
    await flow.later(order["id"], minutes=6)
    await flow.sweep()
    tickets = (await client.get("/v1/admin/support/tickets", headers=auth("support"))).json()
    assert tickets == []
    alert = (await flow.alerts())["not_accepted"]
    r = await client.patch(
        f"/v1/admin/support/tickets/{alert['id']}", json={"status": "resolved"}, headers=auth("support")
    )
    assert r.status_code == 404
    r = await client.post(
        "/v1/support/tickets",
        json={"category": "operations", "description": "Let me in please"},
        headers=auth("customer"),
    )
    assert r.status_code == 422  # not a thing customers can open


async def test_a_shop_that_turns_orders_down_again_and_again(flow, client):
    for _ in range(3):
        order = await flow.paid_order()
        r = await client.post(
            f"{SHOP}/{order['id']}/reject", json={"reason": "Too busy"}, headers=auth("kitchen")
        )
        assert r.status_code == 200, r.text
    alert = (await flow.alerts())["shop_rejections"]
    assert "did not take 3 orders" in alert["text"] and alert["shop"]["id"] == "r-jollof-junction"
    await flow.sweep()
    assert "shop_rejections" in await flow.alerts()  # until somebody has talked to them


async def test_a_shop_whose_food_is_often_late(flow, client):
    await flow.limits(shops={"late_orders_per_week": 2})

    async def cooked_in(minutes: float) -> None:
        order_id = (await flow.paid_order())["id"]
        await flow.accept(order_id, minutes=10)
        rider = await flow.take(order_id)
        await flow.later(order_id, minutes=minutes)
        await flow.ready(order_id)
        await flow.collect(order_id, rider)
        code = {"code": (await flow.codes(order_id, "customer"))["delivery_code"]}
        r = await client.post(f"/v1/rider/deliveries/{order_id}/deliver", json=code, headers=auth(rider))
        assert r.status_code == 200, r.text

    for minutes in (25, 15, 25):  # ten minutes more than promised are still in time
        assert "shop_delays" not in await flow.alerts()
        await cooked_in(minutes)
    alert = (await flow.alerts())["shop_delays"]
    assert "had 2 orders ready much later than promised" in alert["text"]
    assert alert["shop"]["id"] == "r-jollof-junction"


async def test_a_rider_who_gives_every_job_back(flow, client, container):
    await nobody_online(container)
    await online(container, "demo-rider-1")
    for _ in range(3):
        order = await flow.paid_order()
        await flow.accept(order["id"])
        rider = await flow.take(order["id"])
        r = await client.post(
            f"/v1/rider/deliveries/{order['id']}/unassign",
            json={"reason_code": "personal"},
            headers=auth(rider),
        )
        assert r.status_code == 200, r.text
        assert who_is("demo-rider-1") == rider
    alert = (await flow.alerts())["rider_drops"]
    assert "3 deliveries" in alert["text"] and alert["rider"]["id"] == "demo-rider-1"


async def test_a_delivery_whose_event_was_lost_is_finished(flow, container):
    """The server stopped right after the rider delivered: the order must not stay open, nor the rider busy."""
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    await flow.ready(order["id"])
    await flow.collect(order["id"], rider)
    dispatch = container.handlers.dispatch

    async def lost(topic, payload):
        if topic != "order.delivered":
            await dispatch(topic, payload)

    container.handlers.dispatch = lost
    try:
        code = (await flow.codes(order["id"]))["delivery_code"]
        r = await flow.client.post(
            f"/v1/rider/deliveries/{order['id']}/deliver", json={"code": code}, headers=auth(rider)
        )
        assert r.json()["status"] == "delivered"
    finally:
        container.handlers.dispatch = dispatch
    await flow.later(order["id"], minutes=6)
    assert (await flow.sweep())["deliveries"] == 1
    doc = await flow.doc(order["id"])
    assert doc.status == "completed" and doc.settled_at
    assert (await container.repos.riders.get(doc.rider_id)).active_order_ids == []


async def test_nobody_hears_of_a_delay_of_what_has_just_ended(flow, container):
    """The delay was worked out from the order as it was a moment before."""
    order = await flow.paid_order()
    await flow.accept(order["id"])
    before = await flow.doc(order["id"])
    now = datetime.now(UTC)
    later = before.told_delivery_at + timedelta(hours=1)
    await container.repos.orders.update(order["id"], {"status": "delivered"})
    await container.arrivals.apply([before], later, now, tell=True)
    assert "It takes longer" not in flow.told("customer")
    await container.repos.orders.update(order["id"], {"status": before.status.value})
    await container.arrivals.apply([before], later, now, tell=True)
    assert "It takes longer" in flow.told("customer")
