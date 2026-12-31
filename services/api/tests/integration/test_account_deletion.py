"""A customer deletes their own account (Google Play's account deletion rule; ADR-0035)."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select, update
from test_group_orders import DRINK, JOLLOF, add, card, create, join, pay, place, three_friends
from test_money_fixes import FakePaystack, make_older, refunds, use_paystack
from test_order_changes import answered, finish, reported
from test_paid_in_time import page
from test_refund_journeys import BANK, mine, paid_by_transfer
from test_services_and_parcels import DROPOFF_VI, PICKUP, paid_parcel, parcel_quote
from test_support_tickets import answer, ask, desk, do, seen
from test_waybills import ENUGU_RECIPIENT, SENDER
from test_what_stopped import out_for_delivery
from test_whatsapp import ADA_PHONE, enable, link, say

from conftest import ADDRESS, auth, idem, who_is
from gudmeal_api.domain.models import Application
from gudmeal_api.errors import NotFound
from gudmeal_api.ledger import tables
from gudmeal_api.ledger.tables import AuditEvent, FinancialTransaction, LedgerEntry
from gudmeal_api.services.whatsapp import AgentsClient, AgentsError


async def books(container) -> tuple[int, int]:
    async with container.db.session() as s:
        entries = (await s.execute(select(func.count()).select_from(FinancialTransaction))).scalar_one()
        postings = (await s.execute(select(func.count()).select_from(LedgerEntry))).scalar_one()
    return entries, postings


async def test_deleting_an_account_erases_personal_data_and_keeps_the_books(flow, client, container):
    order = await flow.paid_order()
    done = await flow.deliver(order["id"])
    assert (
        await client.post(f"/v1/orders/{order['id']}/receipt", headers=auth("customer"))
    ).status_code == 200
    assert (await client.post("/v1/me/addresses", json=ADDRESS, headers=auth("customer"))).status_code == 201
    r = await client.post(
        "/v1/me/devices",
        json={"installation_id": "phone-of-ada-1", "app": "customer", "platform": "android"},
        headers=auth("customer"),
    )
    assert r.status_code == 204
    r = await client.put(
        "/v1/me/favourites/r-jollof-junction", json={"favourite": True}, headers=auth("customer")
    )
    assert r.status_code == 200
    before_books = await books(container)
    before = await container.repos.orders.get(order["id"])
    assert before is not None and before.customer_name == "Ada Obi"

    r = await client.delete("/v1/me", headers=auth("customer"))
    assert r.status_code == 200, r.text
    assert r.json()["deleted"] is True and r.json()["orders_kept_without_contact_details"] == 1

    # Personal data is gone ...
    assert await container.repos.customers.get("cust-1") is None
    assert await container.repos.get_user("cust-1") is None
    assert await container.repos.push_devices.find(where=[("uid", "==", "cust-1")]) == []
    assert await container.repos.list_addresses("cust-1") == []
    assert await container.repos.store.query("customer_profiles/cust-1/receipts") == []
    assert await container.repos.notifications.find(where=[("recipient_uid", "==", "cust-1")]) == []
    assert container.identity.deleted == ["cust-1"]  # the sign-in account, last

    # ... the order stays for the accounts, without the contact details, its status untouched ...
    after = await container.repos.orders.get(order["id"])
    assert after is not None
    assert after.status.value == done["status"] and after.version == before.version
    assert after.breakdown == before.breakdown and after.payment == before.payment
    assert after.customer_name is None and after.customer_phone is None
    assert after.delivery_address is not None
    assert after.delivery_address.line1 == "Removed" and after.delivery_address.contact_phone is None
    assert after.delivery_address.location.lat == round(ADDRESS["location"]["lat"], 2)
    assert await container.repos.store.get(container.repos.codes_path(order["id"])) is None

    # ... the ledger is not touched, and the deletion is on the audit trail.
    assert await books(container) == before_books
    async with container.db.session() as s:
        audit = (
            (await s.execute(select(AuditEvent).where(AuditEvent.action == "account.deleted")))
            .scalars()
            .all()
        )
    assert [(a.actor_id, a.resource_id) for a in audit] == [("cust-1", "cust-1")]


async def test_a_photo_at_the_door_goes_with_the_account(flow, client, container):
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    rider = who_is((await flow.doc(order["id"])).rider_id)
    photo = {"data": base64.b64encode(b"\xff\xd8\xff" + b"0" * 200).decode()}
    r = await client.post(f"/v1/rider/deliveries/{order['id']}/photo", json=photo, headers=auth(rider))
    assert r.status_code == 201, r.text
    path = (await flow.doc(order["id"])).proof_photo.path
    assert await container.proofs.files.get(path)

    assert (await client.delete("/v1/me", headers=auth("customer"))).status_code == 200
    assert (await flow.doc(order["id"])).proof_photo is None
    with pytest.raises(NotFound):
        await container.proofs.files.get(path)


async def test_an_unfinished_order_blocks_deletion(flow, client, container):
    order = await flow.paid_order()
    r = await client.delete("/v1/me", headers=auth("customer"))
    assert r.status_code == 409
    assert (
        "not finished" in r.json()["error"]["message"] and order["short_code"] in r.json()["error"]["message"]
    )
    assert container.identity.deleted == []
    assert (await container.repos.orders.get(order["id"])).customer_name == "Ada Obi"


async def test_a_payment_just_started_blocks_deletion_but_an_old_unpaid_order_does_not(
    flow, client, container
):
    order = await flow.order()
    r = await client.post(
        f"/v1/orders/{order['id']}/checkout", json={}, headers={**auth("customer"), **idem()}
    )
    assert r.status_code == 200, r.text
    assert (await client.delete("/v1/me", headers=auth("customer"))).status_code == 409
    await container.repos.orders.update(order["id"], {"updated_at": datetime.now(UTC) - timedelta(days=1)})
    await make_older(container, tables.PaymentRecord, "created_at", timedelta(days=1))
    assert (await client.delete("/v1/me", headers=auth("customer"))).status_code == 200


async def test_the_page_of_an_order_that_was_called_off_can_still_bring_money(flow, client, container):
    order = await flow.order()
    r = await client.post(
        f"/v1/orders/{order['id']}/checkout", json={}, headers={**auth("customer"), **idem()}
    )
    assert r.status_code == 200, r.text
    r = await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 200, r.text
    r = await client.delete("/v1/me", headers=auth("customer"))
    assert r.status_code == 409 and "may still arrive" in r.json()["error"]["message"]
    await make_older(container, tables.PaymentRecord, "created_at", timedelta(hours=3))
    assert (await client.delete("/v1/me", headers=auth("customer"))).status_code == 200


@pytest.mark.parametrize("says", ["abandoned", "failed"])
async def test_also_when_the_app_has_asked_how_the_payment_went(flow, client, container, says):
    """Paystack calls a page abandoned as long as nobody has paid there, and after a card that was refused the next one can go
    through."""
    fake = FakePaystack()
    use_paystack(container, fake)
    fake.payment = says
    order_id = (await flow.order())["id"]
    ref = await page(client, order_id)
    r = await client.post("/v1/payments/verify", json={"reference": ref}, headers=auth("customer"))
    assert r.json()["status"] == says
    r = await client.post(f"/v1/orders/{order_id}/cancel", json={}, headers=auth("customer"))
    assert r.json()["status"] == "cancelled", r.text
    r = await client.get("/v1/me/deletion-check", headers=auth("customer"))
    assert r.status_code == 409 and "may still arrive" in r.json()["error"]["message"]


async def test_asking_whether_an_account_can_be_deleted_erases_nothing(flow, client, container):
    """The app and the website ask before they erase the chats with Yummy: a refusal used to come after that."""
    check = "/v1/me/deletion-check"
    order = await flow.paid_order()
    r = await client.get(check, headers=auth("customer"))
    assert r.status_code == 409 and order["short_code"] in r.json()["error"]["message"]
    r = await client.get(check, headers=auth("rider1"))
    assert r.status_code == 409 and "customercare@yummy247.com" in r.json()["error"]["message"]
    assert (await client.get(check, headers=auth("customer2"))).status_code == 204
    assert container.identity.deleted == []


async def test_the_data_export_does_not_name_the_staff_member(client, container):
    ticket = {"category": "other", "description": "Hello there", "channel": "app"}
    opened = (await client.post("/v1/support/tickets", json=ticket, headers=auth("customer"))).json()
    answer = {"status": "resolved", "resolution": "Done"}
    path = f"/v1/admin/support/tickets/{opened['id']}"
    assert (await client.patch(path, json=answer, headers=auth("support"))).status_code == 200
    exported = (await client.get("/v1/me/export", headers=auth("customer"))).json()
    assert exported["tickets"][0]["resolution"] == "Done"
    assert "assigned_to" not in exported["tickets"][0]


async def test_riders_shops_and_staff_are_sent_to_customer_care(client, container):
    for who in ("rider1", "owner", "kitchen", "support", "admin"):
        r = await client.delete("/v1/me", headers=auth(who))
        assert r.status_code == 409, who
        assert "customercare@yummy247.com" in r.json()["error"]["message"]
    # A role given after the token was issued counts too.
    await container.identity.set_claims("cust-3", ["customer", "rider"], {})
    r = await client.delete("/v1/me", headers=auth("customer3"))
    assert r.status_code == 409 and "customercare@yummy247.com" in r.json()["error"]["message"]
    assert container.identity.deleted == []


async def test_account_deletion_is_rate_limited(client):
    codes = [(await client.delete("/v1/me", headers=auth("rider1"))).status_code for _ in range(4)]
    assert codes == [409, 409, 409, 429]


async def test_group_orders_forget_the_name(container):
    """A finished group order keeps the member's share but not their name."""
    from datetime import UTC, datetime, timedelta

    from gudmeal_api.domain.growth import GroupMember, GroupOrder
    from gudmeal_api.security.rbac import Principal

    now = datetime.now(UTC)
    group = GroupOrder(
        id="g1",
        code="ABC234",
        host_uid="cust-2",
        host_name="Bayo",
        restaurant_id="r-jollof-junction",
        restaurant_name="Jollof Junction",
        vertical="food",
        status="ordered",
        members=[
            GroupMember(uid="cust-2", name="Bayo", joined_at=now),
            GroupMember(uid="cust-3", name="Chika", joined_at=now),
        ],
        member_uids=["cust-2", "cust-3"],
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(hours=1),
    )
    await container.repos.group_orders.save(group)
    await container.profiles.delete_account(Principal(uid="cust-2", roles=frozenset({"customer"})))
    saved = await container.repos.group_orders.get("g1")
    assert saved is not None and saved.host_name == "Deleted customer"
    assert [m.name for m in saved.members] == ["Deleted customer", "Chika"]


OTHER = "0803 999 8877"


async def everything(container) -> dict[str, str]:
    """Every field we store, of every document and every row, as text."""
    found = {}
    for path, docs in container.repos.store._collections.items():
        for key, doc in docs.items():
            found |= {f"{path}/{key}.{field}": str(value) for field, value in doc.items()}
    async with container.db.session() as s:
        for table in tables.Base.metadata.sorted_tables:
            for n, row in enumerate((await s.execute(select(table))).mappings()):
                found |= {f"{table.name}[{n}].{field}": str(value) for field, value in row.items()}
    return found


async def test_their_own_words_stay_nowhere(flow, client, container):
    """What people write when they cancel, complain or ask for help can say anything: a number, a street, a name."""
    done = await flow.paid_order()
    await flow.deliver(done["id"])
    await client.post(
        f"/v1/orders/{done['id']}/review",
        json={"food_rating": 2, "comment": f"Cold. Ring me on {OTHER}"},
        headers=auth("customer"),
    )
    order = await flow.paid_order()
    r = await client.post(
        f"/v1/orders/{order['id']}/cancel",
        json={"reason": f"MARK Ada moved to 5 Kofo Abayomi, {OTHER}"},
        headers=auth("customer"),
    )
    assert r.status_code == 200, r.text
    ticket = await ask(client, order_id=done["id"], description=f"MARK call me on {OTHER}")
    await answer(client, ticket, resolution=f"We ring Ada Obi on {OTHER}")
    r = await do(client, ticket, "escalate", reason=f"MARK {OTHER}")
    assert r.status_code == 200, r.text
    await answer(client, ticket, status="resolved", resolution="Solved")
    # Our team and the shop write about them too.
    r = await client.put(
        f"/v1/admin/orders/{done['id']}/score-exclusion",
        json={"excluded": True, "reason": f"Ada Obi gave the wrong house, {OTHER}"},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    assert any("MARK" in v for v in (await everything(container)).values())

    r = await client.delete("/v1/me", headers=auth("customer"))
    assert r.status_code == 200, r.text
    left = await everything(container)
    # Our own reason is also in the log of what our team did, which nobody can change.
    left = {k: v for k, v in left.items() if "MARK" in v or (OTHER in v and not k.startswith("audit_events"))}
    assert left == {}
    kept = await flow.doc(done["id"])
    assert kept.not_counted.reason == "(removed) (removed) gave the wrong house, (number hidden)"
    assert (await flow.get(order["id"], "support"))["cancellation"]["text"] == "The customer cancelled it."


async def test_what_a_friend_wrote_in_a_group_goes_with_their_account(flow, client, container):
    g = await create(client)
    await join(client, g["code"], "customer2")
    await add(client, g["id"], "customer", {**JOLLOF, "notes": "Extra pepper"})
    await add(client, g["id"], "customer2", {**DRINK, "notes": f"I am Bayo, {OTHER}"})
    placed = await place(client, g["id"])
    for who in ("customer2", "customer"):
        await card(client, await pay(client, g["id"], who))
    order_id = placed["order"]["id"]
    r = await client.delete("/v1/me", headers=auth("customer2"))
    assert r.status_code == 409 and "not finished yet" in r.json()["error"]["message"], "their food is coming"
    await flow.deliver(order_id)
    assert (await client.delete("/v1/me", headers=auth("customer2"))).status_code == 200
    group = await container.repos.group_orders.get(g["id"])
    assert sorted(str(ln.notes) for ln in group.lines) == ["Extra pepper", "None"]
    assert sorted(str(ln.notes) for ln in (await flow.doc(order_id)).lines) == ["Extra pepper", "None"]


async def test_whatsapp_is_disconnected_with_the_account(client, container):
    agents = enable(container)
    await link(client, container)
    assert (await client.delete("/v1/me", headers=auth("customer"))).status_code == 200
    assert not container.repos.store._collections.get("whatsapp_links")
    assert not container.repos.store._collections.get("whatsapp_accounts")
    await say(client, container, ADA_PHONE, text="jollof please")
    assert agents.calls == [], "Yummy does not talk for an account that is gone"


async def test_the_chats_with_yummy_go_also_when_the_app_could_not_reach_it(client, container, pubsub):
    """The apps ask Yummy first and go on without an answer. The server asks by itself, and again until it worked."""
    yummy = container.whatsapp.agents
    assert (await client.delete("/v1/me", headers=auth("customer"))).status_code == 200
    assert await pubsub.deliver("account.deleted") == 1 and yummy.forgotten == ["cust-1"]

    asked = []

    def answers(request: httpx.Request) -> httpx.Response:
        asked.append((request.method, str(request.url), request.headers["authorization"].split(".")[0]))
        return httpx.Response(503 if len(asked) == 1 else 204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(answers)) as http:
        container.whatsapp.agents = AgentsClient(http, "http://yummy.test/")
        event = {"uid": "cust-1"}
        with pytest.raises(AgentsError):  # the bus brings the event again
            await container.handlers.dispatch("account.deleted", event)
        await container.handlers.dispatch("account.deleted", event)
    assert asked == [("DELETE", "http://yummy.test/v1/threads", "Bearer gmc1")] * 2


async def test_a_refund_that_is_still_owed_keeps_the_account(flow, client, container):
    """Once the account is gone nobody can say where the money should go."""
    order_id = (await paid_by_transfer(flow, client))["id"]
    await flow.accept(order_id)
    question = await reported(client, order_id)
    await answered(client, order_id, question["id"], "remove")
    await finish(flow, client, order_id)
    [own] = await mine(client, order_id)
    assert own["status"] == "needs_details"
    code = (await flow.doc(order_id)).short_code
    for r in (
        await client.get("/v1/me/deletion-check", headers=auth("customer")),
        await client.delete("/v1/me", headers=auth("customer")),
    ):
        assert r.status_code == 409
        said = r.json()["error"]["message"]
        assert code in said and "₦5,268.75" in said and "add your bank account" in said
    url = f"/v1/orders/{order_id}/refunds/{own['id']}/bank-details"
    r = await client.post(url, json={**BANK, "confirm": True}, headers=auth("customer"))
    assert r.status_code == 200, r.text
    [row] = await refunds(container, order_id)
    for state, free in (("processing", False), ("failed", False), ("succeeded", True)):
        async with container.db.transaction() as s:
            await s.execute(
                update(tables.RefundRecord).values(status=state).where(tables.RefundRecord.id == row.id)
            )
        r = await client.get("/v1/me/deletion-check", headers=auth("customer"))
        assert r.status_code == (204 if free else 409), state
        assert free or "is not finished yet" in r.json()["error"]["message"]


async def test_a_friend_whose_share_comes_back_keeps_the_account_too(client, container):
    g = await three_friends(client)
    placed = await place(client, g["id"])
    order_id = placed["order"]["id"]
    for who in ("customer3", "customer"):
        await card(client, await pay(client, g["id"], who))
    waits = await client.delete("/v1/me", headers=auth("customer3"))  # who has paid, while others have not
    assert waits.status_code == 409 and "group order" in waits.json()["error"]["message"]
    r = await pay(client, g["id"], "customer2")
    refused = await client.delete("/v1/me", headers=auth("customer2"))
    assert refused.status_code == 409
    ref = r.json()["payment"]["reference"]
    await client.post(f"/v1/dev/sandbox-checkout/{ref}/complete?outcome=success&channel=bank_transfer")
    r = await client.post(
        f"/v1/partner/restaurants/r-jollof-junction/orders/{order_id}/reject",
        json={"reason": "Out of rice"},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text
    [own] = await mine(client, order_id, "customer2")
    assert own["status"] == "needs_details"
    refused = await client.delete("/v1/me", headers=auth("customer2"))
    assert refused.status_code == 409, "the order is the host's, but this money is theirs"


async def test_quotes_and_an_old_application_go_too(flow, client, container):
    await flow.quote()
    q = await parcel_quote(client)
    assert await container.repos.parcel_quotes.get(q["id"])
    await container.repos.applications.save(
        Application(
            id="app-1",
            type="restaurant",
            applicant_uid="cust-1",
            status="rejected",
            data={"business_name": "Ada's Kitchen", "contact_name": "Ada Obi", "contact_phone": OTHER},
            submitted_at=datetime.now(UTC),
        )
    )
    assert (await client.delete("/v1/me", headers=auth("customer"))).status_code == 200
    for quotes in (container.repos.quotes, container.repos.parcel_quotes):
        assert await quotes.find(where=[("customer_id", "==", "cust-1")]) == []
    left = await container.repos.applications.get("app-1")
    assert left.data == {"business_name": "Ada's Kitchen", "contact_name": "Deleted customer"}


async def named(container, *words: str) -> dict[str, str]:
    """What still says one of these. The demo shops share streets with the demo people."""
    found = await everything(container)
    return {k: v for k, v in found.items() if any(w in v for w in words) and not k.startswith("restaurant_")}


def doors(container) -> list[str]:
    """Orders that still say to some metres where something was collected or brought."""
    found = []
    for key, doc in container.repos.store._collections["orders"].items():
        address = doc.get("delivery_address") or {}
        for name, at in (("from", doc["restaurant_location"]), ("to", address.get("location"))):
            if at and (at["lat"], at["lng"]) != (round(at["lat"], 2), round(at["lng"], 2)):
                found.append(f"{key} {name}")
    return found


async def test_a_package_of_a_deleted_account_has_no_door_left(flow, client, container):
    parcel = await paid_parcel(client)
    rider = await flow.take(parcel["id"])
    await flow.collect(parcel["id"], rider)
    code = (await flow.codes(parcel["id"]))["delivery_code"]
    path = f"/v1/rider/deliveries/{parcel['id']}/deliver"
    assert (await client.post(path, json={"code": code}, headers=auth(rider))).status_code == 200
    [job] = await container.repos.assignments.find(where=[("order_id", "==", parcel["id"])])
    assert (await client.delete("/v1/me", headers=auth("customer"))).status_code == 200
    [left] = await container.repos.assignments.find(where=[("order_id", "==", parcel["id"])])
    assert (left.pickup.lat, left.pickup.lng) == (round(job.pickup.lat, 2), round(job.pickup.lng, 2))
    kept = await flow.doc(parcel["id"])
    assert (kept.restaurant_name, kept.restaurant_address) == ("Package", "")
    assert doors(container) == []
    theirs = (PICKUP["name"], PICKUP["line1"], DROPOFF_VI["name"], DROPOFF_VI["line1"], "Ada Obi")
    assert await named(container, *theirs) == {}


async def test_a_waybill_of_a_deleted_account_has_no_door_left(flow, client, container):
    order_id, leg_id, rider = await out_for_delivery(client, container)
    code = (await flow.codes(leg_id))["delivery_code"]
    path = f"/v1/rider/deliveries/{leg_id}/deliver"
    assert (await client.post(path, json={"code": code}, headers=auth(rider))).status_code == 200
    for each in (leg_id, order_id):
        await flow.later(each, days=3)
    await flow.sweep()
    hub = (await flow.doc(leg_id)).restaurant_address
    assert (await client.delete("/v1/me", headers=auth("customer"))).status_code == 200
    assert (await flow.doc(leg_id)).restaurant_address == hub, "ours, not theirs"
    first = await flow.doc(f"{order_id}-fm")
    assert (first.restaurant_address, first.restaurant_name.split()[0]) == ("", "Waybill")
    assert sorted(doors(container)) == sorted([f"{order_id} from", f"{leg_id} from"]), "only our hubs"
    theirs = (SENDER["name"], SENDER["line1"], ENUGU_RECIPIENT["name"], ENUGU_RECIPIENT["line1"])
    assert await named(container, *theirs) == {}


async def test_how_our_team_knew_that_it_had_arrived(flow, client, container):
    """What we wrote down when we confirmed a delivery names the customer too."""
    order_id = (await flow.paid_order())["id"]
    await flow.accept(order_id)
    rider = await flow.take(order_id)
    await flow.ready(order_id)
    await flow.collect(order_id, rider)
    r = await client.post(
        f"/v1/admin/orders/{order_id}/transition",
        json={
            "to": "delivered",
            "reason": "The rider's phone is dead, Ada Obi says",
            "confirmation": {"kind": "called_customer", "note": f"Ada Obi on {OTHER} says she has it"},
        },
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    await flow.later(order_id, days=3)
    await flow.sweep()
    assert (await client.delete("/v1/me", headers=auth("customer"))).status_code == 200
    events = await container.repos.order_events.find(where=[("order_id", "==", order_id)])
    [sure] = [e.metadata["confirmation"] for e in events if e.metadata.get("confirmation")]
    assert sure["kind"] == "called_customer"
    assert sure["note"] == "(removed) (removed) on (number hidden) says she has it"
    assert not any("Ada" in str(e.model_dump()) for e in events)


async def test_an_open_request_goes_with_the_account(flow, client, container):
    ticket = await ask(client, "customer2", category="other", description="Please call me back")
    assert (await client.delete("/v1/me", headers=auth("customer2"))).status_code == 200
    assert await desk(client, status="active") == []
    closed = await seen(client, ticket, "support")
    assert (closed["status"], closed["notes"][-1]["text"]) == ("closed", "They deleted their account")
    # Whoever still had it on the screen answers: nobody is told, so nothing about them is kept again.
    await answer(client, ticket, status="resolved", resolution="We could not reach you")
    assert await container.repos.notifications.find(where=[("recipient_uid", "==", "cust-2")]) == []
