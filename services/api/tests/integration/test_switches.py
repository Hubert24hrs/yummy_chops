"""The switches in the Command Centre → Config: every one of them works, and pharmacies wait on a real server until the
owner has a legal answer (medicines need the Pharmacy Council of Nigeria's licence)."""

from __future__ import annotations

from conftest import ADDRESS, LEKKI, auth, make_container
from gudmeal_api.services.switches import Switches

KEYS = {"pharmacies"}


async def switch(client, key: str, on: bool) -> None:
    r = await client.put(f"/v1/admin/flags/{key}", json={"enabled": on}, headers=auth("admin"))
    assert r.status_code == 200, r.text


async def test_only_switches_that_do_something_are_listed(client):
    flags = (await client.get("/v1/admin/flags", headers=auth("admin"))).json()
    assert set(flags) == KEYS
    assert all(f["enabled"] and f["key"] == key and len(f["description"]) > 20 for key, f in flags.items())
    assert [f["name"] for f in flags.values()] == ["Pharmacies"]
    assert (await client.get("/v1/config/public")).json()["features"] == dict.fromkeys(KEYS, True)

    for gone in ("ai_concierge", "pay_on_delivery", "wallet_topups"):
        r = await client.put(f"/v1/admin/flags/{gone}", json={"enabled": True}, headers=auth("admin"))
        assert r.status_code == 404
    r = await client.put("/v1/admin/flags/pharmacies", json={"enabled": False}, headers=auth("support"))
    assert r.status_code == 403


async def test_a_real_server_starts_with_pharmacies_closed():
    c = await make_container(demo=False)
    try:
        real = Switches(c.repos, real=True)
        assert not await real.on("pharmacies")
        await real.set("pharmacies", True, "the-owner")  # the licence has come
        assert await real.on("pharmacies")
    finally:
        await c.close()


async def test_closed_pharmacies_are_neither_shown_nor_sold(client, container):
    async def shown() -> dict[str, object]:
        listed = (await client.get("/v1/restaurants?vertical=pharmacy&city=lagos")).json()
        found = (await client.get("/v1/search?q=paracetamol")).json()
        services = {s["id"]: s for s in (await client.get("/v1/services?city=lagos")).json()}
        return {
            "listed": len(listed),
            "products found": sum(1 for i in found["items"] if i["vertical"] == "pharmacy"),
            "shops found": sum(1 for r in found["restaurants"] if r["vertical"] == "pharmacy"),
            "categories": len((await client.get("/v1/services/pharmacy/categories?city=lagos")).json()),
            "kinds": len((await client.get("/v1/cuisines?vertical=pharmacy")).json()),
            "open": services["pharmacy"]["available"],
            "said to be open": "coming_soon" not in services["pharmacy"],
            "page": (await client.get("/v1/restaurants/p-carefirst")).status_code,
        }

    async def quote():
        menu = await container.repos.list_items("p-carefirst")
        item = next(
            i for i in menu if i.is_available and not i.requires_prescription and not i.option_group_ids
        )
        return await client.post(
            "/v1/quotes",
            json={
                "restaurant_id": "p-carefirst",
                "fulfillment": "delivery",
                "delivery_address": ADDRESS,
                "lines": [{"item_id": item.id, "quantity": 3}],
            },
            headers=auth("customer"),
        )

    before = await shown()
    assert before["page"] == 200 and before["open"] is True and all(before.values())
    assert (await quote()).status_code == 201

    await switch(client, "pharmacies", False)
    after = await shown()
    assert after["page"] == 404
    assert not any(v for k, v in after.items() if k != "page"), after
    r = await quote()
    assert r.status_code == 409 and "Pharmacies are not open" in r.json()["error"]["message"]
    # Food is not affected.
    assert (await client.get(f"/v1/restaurants?vertical=food&lat={LEKKI['lat']}&lng={LEKKI['lng']}")).json()

    await switch(client, "pharmacies", True)
    assert await shown() == before


async def test_a_pharmacy_hears_why_it_cannot_open_yet(client, container):
    await container.repos.restaurants.update(
        "p-carefirst", {"status": "pending", "is_accepting_orders": False}
    )
    url = "/v1/partner/restaurants/p-carefirst/accepting"
    await switch(client, "pharmacies", False)
    r = await client.put(url, json={"accepting": True}, headers=auth("admin"))
    assert r.status_code == 422 and "Pharmacy Council of Nigeria" in r.json()["error"]["message"]
    await switch(client, "pharmacies", True)
    r = await client.put(url, json={"accepting": True}, headers=auth("admin"))
    assert r.status_code == 200, r.text
