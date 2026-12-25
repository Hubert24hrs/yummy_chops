"""A customer deletes their own account (Google Play's account deletion rule; ADR-0035)."""

from __future__ import annotations

import base64

import pytest
from sqlalchemy import func, select

from conftest import ADDRESS, auth, idem, who_is
from gudmeal_api.errors import NotFound
from gudmeal_api.ledger.tables import AuditEvent, FinancialTransaction, LedgerEntry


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


async def test_a_photo_at_the_door_and_a_block_go_with_the_account(flow, client, container):
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    rider = who_is((await flow.doc(order["id"])).rider_id)
    photo = {"data": base64.b64encode(b"\xff\xd8\xff" + b"0" * 200).decode()}
    r = await client.post(f"/v1/rider/deliveries/{order['id']}/photo", json=photo, headers=auth(rider))
    assert r.status_code == 201, r.text
    path = (await flow.doc(order["id"])).proof_photo.path
    assert await container.proofs.files.get(path)
    r = await client.put(
        "/v1/admin/customers/cust-1/blocked",
        json={"blocked": True, "reason": "Asked for the same refund five times"},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text

    assert (await client.delete("/v1/me", headers=auth("customer"))).status_code == 200
    assert (await flow.doc(order["id"])).proof_photo is None
    with pytest.raises(NotFound):
        await container.proofs.files.get(path)
    assert await container.repos.blocked_customers.get("cust-1") is None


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

    from datetime import UTC, datetime, timedelta

    await container.repos.orders.update(order["id"], {"updated_at": datetime.now(UTC) - timedelta(days=1)})
    assert (await client.delete("/v1/me", headers=auth("customer"))).status_code == 200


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
