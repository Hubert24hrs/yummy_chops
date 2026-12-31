"""A release can be taken back (docs/DEPLOYMENT.md §7): this version then reads what a later one has written."""

from __future__ import annotations

from test_support_tickets import answer, ask, desk, seen

from conftest import auth
from gudmeal_api.domain.notices import PhoneApp


async def test_a_request_of_a_kind_that_only_a_later_version_has(client, container):
    ticket = await ask(client, description="It never came")
    path = f"support_tickets/{ticket['id']}"
    await container.repos.store.update(path, {"category": "a_later_kind", "later": {"more": 1}})

    assert (await seen(client, ticket))["category"] == "other"
    assert await desk(client, status="active") == [ticket["id"]]
    await answer(client, ticket, status="resolved", resolution="Sorry about that")
    # The later version finds everything again.
    kept = await container.repos.store.get(path)
    assert kept["category"] == "a_later_kind" and kept["later"] == {"more": 1}
    assert kept["status"] == "resolved" and kept["resolution"] == "Sorry about that"


async def test_what_customers_send_is_still_one_of_ours(client):
    ticket = {"category": "a_later_kind", "description": "It never came"}
    r = await client.post("/v1/support/tickets", json=ticket, headers=auth("customer"))
    assert r.status_code == 422


async def test_an_app_that_only_a_later_version_has_does_not_stop_the_notices_to_the_others(
    client, container
):
    phone = {"installation_id": "installation-1", "app": "customer", "platform": "android"}
    assert (await client.post("/v1/me/devices", json=phone, headers=auth("owner"))).status_code == 204
    [mine] = await container.notifier.phones("demo-owner-1", (PhoneApp.CUSTOMER,))
    later = {**mine.model_dump(mode="json"), "id": "w1", "app": "watch", "platform": "wearos"}
    await container.repos.store.set("push_devices/w1", later)
    assert [p.id for p in await container.notifier.phones("demo-owner-1", (PhoneApp.CUSTOMER,))] == [mine.id]
