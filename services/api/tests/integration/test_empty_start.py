"""The launch: production starts from an empty database, without the demo data the other tests use. Whatever a real shop,
rider or customer needs must be there from the start, or something the team can enter."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from test_rider_kyc import DETAILS, JPEG, PDF, b64

from conftest import ADDRESS, LEKKI, _p, auth, idem, make_container
from gudmeal_api.container import Container
from gudmeal_api.domain.models import KYC_DOCUMENTS
from gudmeal_api.main import create_app

ENUGU = {"lat": 6.4402, "lng": 7.4943}
DOOR = {
    "label": "Home",
    "line1": "21 Zik Avenue",
    "area": "Uwani",
    "location": {"lat": 6.4312, "lng": 7.4905},
    "contact_phone": "+2348011111111",
}
MENU = """category,name,price,size,description,available,type,serves,allergens,suitable for
Rice,Jollof rice and chicken,"₦3,500",,With coleslaw,yes,main,1,egg,
Rice,Ofada rice and ayamase,4000,,,yes,main,1,,
Drinks,Zobo,800,50cl,,yes,drink,1,,vegan
"""


@pytest.fixture
async def empty() -> AsyncIterator[Container]:
    c = await make_container(demo=False)
    yield c
    await c.close()


@pytest.fixture
async def web(empty: Container) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=create_app(empty.settings, container=empty))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


async def ok(response: httpx.Response, status: int = 200) -> dict:
    assert response.status_code == status, (
        f"{response.request.method} {response.request.url}: {response.text}"
    )
    return response.json()


def sign_in_again(c: Container, who: str, uid: str, *roles: str, **kw) -> None:
    """The app refreshes the sign-in token, which then carries the new role."""
    getattr(c.verifier, "_fallback", c.verifier).principals[who] = _p(uid, *roles, **kw)


async def test_we_deliver_in_lagos_and_enugu_before_the_first_shop_joins(web):
    config = await ok(await web.get("/v1/config/public"))
    assert {"Lagos Mainland", "Enugu"} <= {z["name"] for z in config["zones"]}
    for city in ("lagos", "enugu"):
        services = {s["id"]: s for s in await ok(await web.get("/v1/services", params={"city": city}))}
        assert services["parcel"]["available"] is True
        assert not any(s["available"] for name, s in services.items() if name != "parcel")
        assert await ok(await web.get("/v1/restaurants", params={"city": city, "vertical": "all"})) == []
    stop = {
        "name": "Ada Obi",
        "phone": "+2348022222222",
        **{k: ADDRESS[k] for k in ("line1", "area", "location")},
    }
    there = {**stop, "line1": "7 Ajose Adeogun Street", "area": "Victoria Island"}
    package = {
        "pickup": stop,
        "dropoff": {**there, "location": {"lat": 6.4281, "lng": 3.4219}},
        "size": "small",
        "contents": "Documents",
    }
    quote = await ok(await web.post("/v1/parcels/quotes", json=package, headers=auth("customer")), 201)
    assert quote["breakdown"]["total_kobo"] > 0
    far = {**package, "dropoff": {**there, "location": {"lat": 9.0765, "lng": 7.3986}}}  # Abuja
    r = await web.post("/v1/parcels/quotes", json=far, headers=auth("customer"))
    assert r.json()["error"]["code"] == "out_of_delivery_area", r.text


async def test_every_page_of_the_command_centre_opens(web):
    pages = {
        "admin": "overview analytics orders riders riders/live restaurants applications rider-kyc refunds payments "
        "businesses audit flags growth hubs vouchers config/pricing config/growth config/logistics maps/status "
        "support/tickets emergencies",
        "finance": "ledger cash settlements payouts seller-payouts",
    }
    for who, names in pages.items():
        for name in names.split():
            await ok(await web.get(f"/v1/admin/{name}", headers=auth(who)))


async def test_the_first_shop_the_first_rider_and_the_first_order(web, empty):
    # A restaurant in Enugu, with a branch in Lagos, signs up and is approved.
    sign_up = {
        "business_name": "Nkwobi Corner",
        "vertical": "food",
        "cac_number": "RC123456",
        "contact_name": "Ify",
        "contact_phone": "+2348022222222",
        "email": "hello@nkwobicorner.test",
        "address": "12 Ogui Road",
        "area": "Ogui",
        "location": ENUGU,
        "cuisines": ["Nigerian"],
        "branches": [{"address": "5 Admiralty Way", "area": "Lekki Phase 1", "location": LEKKI}],
    }
    application = await ok(
        await web.post("/v1/applications/restaurant", json=sign_up, headers=auth("customer2")), 201
    )
    decide = f"/v1/admin/applications/{application['id']}/decision"
    await ok(await web.post(decide, json={"approve": True}, headers=auth("ops")))
    shops = {r.area: r for r in await empty.repos.restaurants.find()}
    assert {area: r.city for area, r in shops.items()} == {"Ogui": "enugu", "Lekki Phase 1": "lagos"}
    shop = shops["Ogui"].id
    sign_in_again(
        empty, "ify", "cust-2", "restaurant_owner", restaurants={r.id: "owner" for r in shops.values()}
    )
    base = f"/v1/partner/restaurants/{shop}"
    here = await ok(await web.get(f"{base}/location", headers=auth("ify")))
    assert here["in_service_area"] is True and here["zone"]

    # Its menu comes from a spreadsheet; then it opens.
    r = await web.post(f"{base}/menu/import", json={"csv": MENU, "apply": True}, headers=auth("ify"))
    assert (await ok(r))["created"] == 3, r.text
    always = {
        "timezone": "Africa/Lagos",
        "weekly": {str(d): [{"open": "00:00", "close": "23:59"}] for d in range(7)},
    }
    await ok(await web.patch(f"{base}/settings", json={"opening_hours": always}, headers=auth("ify")))
    opened = await ok(await web.put(f"{base}/accepting", json={"accepting": True}, headers=auth("ify")))
    assert opened["status"] == "active"
    [card] = await ok(await web.get("/v1/restaurants", params={"city": "enugu", "vertical": "food"}))
    assert card["id"] == shop and card["name"] == "Nkwobi Corner"

    # A rider signs up, completes the KYC and is approved; a bank account, then online.
    rider = {
        "full_name": "Chika Rider",
        "phone": "+2348033333333",
        "email": "chika@example.com",
        "residential_address": "4 Zik Avenue, Enugu",
    }
    application = await ok(
        await web.post("/v1/applications/rider", json=rider, headers=auth("customer3")), 201
    )
    sign_in_again(empty, "chika", "cust-3", "rider", name="Chika Rider")
    await ok(await web.put("/v1/rider/kyc", json=DETAILS, headers=auth("chika")))
    for kind in KYC_DOCUMENTS:
        photo = {"data": b64(PDF if kind.endswith("_form") else JPEG)}
        await ok(await web.post(f"/v1/rider/kyc/documents/{kind}", json=photo, headers=auth("chika")))
    await ok(await web.post("/v1/rider/kyc/submit", headers=auth("chika")))
    decide = f"/v1/admin/applications/{application['id']}/decision"
    await ok(await web.post(decide, json={"approve": True}, headers=auth("ops")))
    [bank, *_] = await ok(await web.get("/v1/rider/banks", headers=auth("chika")))
    account = {"bank_code": bank["code"], "account_number": "0123456789"}
    await ok(await web.put("/v1/rider/bank", json=account, headers=auth("chika")))
    await ok(await web.put("/v1/rider/availability", json={"online": True}, headers=auth("chika")))
    r = await web.post("/v1/rider/location", json=ENUGU, headers=auth("chika"))
    assert r.status_code in (200, 204), r.text

    # The first customer orders, pays, and gets their food.
    menu = await ok(await web.get(f"/v1/restaurants/{shop}"))
    plate = next(i for s in menu["sections"] for i in s["items"] if i["name"] == "Jollof rice and chicken")
    assert plate["allergens"] == ["egg"]
    cart = {
        "restaurant_id": shop,
        "lines": [{"item_id": plate["id"], "quantity": 2}],
        "fulfillment": "delivery",
        "delivery_address": DOOR,
    }
    quote = await ok(await web.post("/v1/quotes", json=cart, headers=auth("customer")), 201)
    order = await ok(
        await web.post(
            "/v1/orders",
            json={"quote_id": quote["id"], "channel": "web"},
            headers={**auth("customer"), **idem()},
        ),
        201,
    )
    checkout = await ok(
        await web.post(f"/v1/orders/{order['id']}/checkout", json={}, headers={**auth("customer"), **idem()})
    )
    await web.post(f"/v1/dev/sandbox-checkout/{checkout['reference']}/complete?outcome=success")
    await ok(
        await web.post(f"{base}/orders/{order['id']}/accept", json={"prep_minutes": 10}, headers=auth("ify"))
    )
    [offer] = await ok(await web.get("/v1/rider/offers", headers=auth("chika")))
    await ok(await web.post(f"/v1/rider/offers/{offer['id']}/accept", headers=auth("chika")))
    await ok(await web.post(f"/v1/rider/deliveries/{order['id']}/pickup", headers=auth("chika")))
    codes = await ok(await web.get(f"/v1/orders/{order['id']}/codes", headers=auth("customer")))
    code = {"code": codes["delivery_code"]}
    await ok(await web.post(f"/v1/rider/deliveries/{order['id']}/deliver", json=code, headers=auth("chika")))
    done = await ok(await web.get(f"/v1/orders/{order['id']}", headers=auth("customer")))
    assert done["status"] == "completed"

    # The shop's statement and the rider's withdrawal, to the bank accounts they gave.
    now = datetime.now(UTC)
    period = {"period_start": (now - timedelta(days=1)).isoformat(), "period_end": now.isoformat()}
    await ok(await web.post("/v1/admin/settlements/generate", json=period, headers=auth("finance")), 201)
    [statement] = await ok(await web.get("/v1/admin/settlements", headers=auth("finance")))
    assert statement["restaurant_name"] == "Nkwobi Corner" and statement["net_kobo"] > 0
    earnings = await ok(await web.get("/v1/rider/earnings", headers=auth("chika")))
    assert earnings["available_kobo"] > 0 and earnings["bank"]["account_last4"] == "6789"
    books = (await ok(await web.get("/v1/admin/ledger", headers=auth("finance"))))["trial_balance"]
    assert books["debits_kobo"] == books["credits_kobo"] > 0
