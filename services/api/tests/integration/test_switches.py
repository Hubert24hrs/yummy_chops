"""The switches in the Command Centre → Config: every one of them works, and two of them wait on a real server until
the owner has a legal answer (medicines need the Pharmacy Council of Nigeria's licence; money kept in the wallet needs a
lawyer's word on the Central Bank's rules)."""

from __future__ import annotations

from datetime import timedelta

from conftest import ADDRESS, LEKKI, auth, idem, make_container
from gudmeal_api.domain.growth import Membership
from gudmeal_api.ledger.tables import utcnow
from gudmeal_api.services.switches import Switches

KEYS = {"pay_on_delivery", "wallet_topups", "pharmacies"}


async def switch(client, key: str, on: bool) -> None:
    r = await client.put(f"/v1/admin/flags/{key}", json={"enabled": on}, headers=auth("admin"))
    assert r.status_code == 200, r.text


async def test_only_switches_that_do_something_are_listed(client):
    flags = (await client.get("/v1/admin/flags", headers=auth("admin"))).json()
    assert set(flags) == KEYS
    assert all(f["enabled"] and f["key"] == key and len(f["description"]) > 20 for key, f in flags.items())
    assert [f["name"] for f in flags.values()] == ["Pay on delivery", "Wallet top-ups", "Pharmacies"]
    assert (await client.get("/v1/config/public")).json()["features"] == dict.fromkeys(KEYS, True)

    r = await client.put("/v1/admin/flags/ai_concierge", json={"enabled": False}, headers=auth("admin"))
    assert r.status_code == 404
    r = await client.put("/v1/admin/flags/pharmacies", json={"enabled": False}, headers=auth("support"))
    assert r.status_code == 403


async def test_a_real_server_starts_with_pharmacies_and_wallet_topups_closed():
    c = await make_container(demo=False)
    try:
        real = Switches(c.repos, real=True)
        assert {k: await real.on(k) for k in KEYS} == {
            "pay_on_delivery": True,
            "wallet_topups": False,
            "pharmacies": False,
        }
        await real.set("pharmacies", True, "the-owner")  # the licence has come
        assert await real.on("pharmacies") and not await real.on("wallet_topups")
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


async def test_closed_wallet_topups_leave_the_money_in_the_wallet_usable(flow, client, container):
    async def top_up():
        return await client.post(
            "/v1/wallet/topups", json={"amount_kobo": 2_000_000}, headers={**auth("customer"), **idem()}
        )

    r = await top_up()
    assert r.status_code == 201, r.text
    await client.post(f"/v1/dev/sandbox-checkout/{r.json()['reference']}/complete?outcome=success")
    assert (await client.get("/v1/wallet", headers=auth("customer"))).json()["topups"] is True

    await switch(client, "wallet_topups", False)
    w = (await client.get("/v1/wallet", headers=auth("customer"))).json()
    assert (w["topups"], w["enabled"], w["balance_kobo"]) == (False, True, 2_000_000)
    assert (await client.get("/v1/config/public")).json()["wallet"]["topups"] is False
    r = await top_up()
    assert r.status_code == 422 and "add money" in r.json()["error"]["message"]

    order = await flow.order()
    r = await client.post(
        f"/v1/orders/{order['id']}/checkout",
        json={"provider": "wallet"},
        headers={**auth("customer"), **idem()},
    )
    assert r.status_code == 200, r.text
    # Too little in the wallet: "top up" would be bad advice now.
    big = await flow.order()
    options = (await client.get(f"/v1/orders/{big['id']}/payment-options", headers=auth("customer"))).json()
    wallet = next(m for m in options["methods"] if m["id"] == "wallet")
    if not wallet["available"]:
        assert "Top up" not in wallet["reason"]


async def test_a_plus_reminder_does_not_ask_for_a_closed_top_up(client, container):
    """Plus renews from the wallet; while nobody can add money to it, the member is told to renew in the app."""
    now = utcnow()
    await container.repos.memberships.save(
        Membership(
            uid="cust-1", member_since=now, paid_through=now + timedelta(hours=20), periods=1, updated_at=now
        )
    )
    await switch(client, "wallet_topups", False)
    assert (await container.membership.renew_due())["reminded"] == 1
    note = (await client.get("/v1/me/notifications", headers=auth("customer"))).json()[0]
    assert (
        note["title"] == "Keep Yummy Chops Plus" and "Renew" in note["body"] and "op up" not in note["body"]
    )
