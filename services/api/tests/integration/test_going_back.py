"""A release can be taken back (docs/DEPLOYMENT.md §7): this version then reads what a later one has written."""

from __future__ import annotations

from conftest import auth
from gudmeal_api.domain.notices import PhoneApp


async def test_a_request_of_a_kind_that_only_a_later_version_has(client, container):
    ticket = {"category": "other", "description": "It never came"}
    opened = (await client.post("/v1/support/tickets", json=ticket, headers=auth("customer"))).json()
    path = f"support_tickets/{opened['id']}"
    messages = [{"by": "customer", "text": "Hello?"}]
    await container.repos.store.update(path, {"category": "not_received", "messages": messages})

    [seen] = (await client.get("/v1/support/tickets", headers=auth("customer"))).json()
    assert seen["category"] == "other"
    [seen] = (await client.get("/v1/admin/support/tickets?status=active", headers=auth("support"))).json()
    assert seen["description"] == "It never came"
    r = await client.patch(
        f"/v1/admin/support/tickets/{opened['id']}",
        json={"status": "resolved", "resolution": "Sorry"},
        headers=auth("support"),
    )
    assert r.status_code == 200, r.text
    # The later version finds everything again.
    kept = await container.repos.store.get(path)
    assert kept["category"] == "not_received" and kept["messages"] == messages
    assert kept["status"] == "resolved" and kept["resolution"] == "Sorry"


async def test_what_customers_send_is_still_one_of_ours(client):
    ticket = {"category": "not_received", "description": "It never came"}
    r = await client.post("/v1/support/tickets", json=ticket, headers=auth("customer"))
    assert r.status_code == 422


async def test_a_browser_that_a_later_version_sends_notices_to(client, container):
    phone = {"installation_id": "installation-1", "app": "customer", "platform": "android"}
    assert (await client.post("/v1/me/devices", json=phone, headers=auth("owner"))).status_code == 204
    [mine] = await container.notifier.phones("demo-owner-1", (PhoneApp.CUSTOMER,))
    browser = {**mine.model_dump(mode="json"), "id": "b1", "app": "shop", "platform": "web"}
    await container.repos.store.set("push_devices/b1", browser)
    assert [p.id for p in await container.notifier.phones("demo-owner-1", (PhoneApp.CUSTOMER,))] == [mine.id]
