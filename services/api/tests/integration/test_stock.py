"""Shops that count what they have (services/stock.py): orders take from it, and with none left an item is sold out."""

from __future__ import annotations

import asyncio

import pytest

from conftest import auth, idem

SHOP = "r-jollof-junction"
DRINK = "r-jollof-junction-drink-0"


async def count(client, left: int | None, item: str = DRINK, who: str = "kitchen"):
    return await client.put(
        f"/v1/partner/restaurants/{SHOP}/items/{item}/stock", json={"left": left}, headers=auth(who)
    )


async def on_menu(client, item: str = DRINK) -> dict:
    """As customers see it."""
    page = (await client.get(f"/v1/restaurants/{SHOP}")).json()
    return next(i for section in page["sections"] for i in section["items"] if i["id"] == item)


def drinks(number: int) -> dict:
    return {"lines": [{"item_id": DRINK, "quantity": number, "selections": []}]}


async def asks(client, number: int):
    """What a quote for so many drinks answers."""
    return await client.post(
        "/v1/quotes",
        json={"restaurant_id": SHOP, "fulfillment": "pickup", **drinks(number)},
        headers=auth("customer2"),
    )


async def test_orders_take_from_it_until_none_is_left(flow, client, container):
    assert (await count(client, 40)).status_code == 200
    assert (await on_menu(client))["stock_left"] is None  # plenty: that is the shop's own business
    await count(client, 3)
    assert (await on_menu(client))["stock_left"] == 3
    refused = await asks(client, 4)
    assert refused.status_code == 409 and refused.json()["error"]["message"].startswith("Only 3 left of")
    assert refused.json()["error"]["details"]["left"] == 3

    order = await flow.paid_order(**drinks(3))
    item = await container.repos.items.get(DRINK)
    assert (item.stock_left, item.is_available) == (0, False)
    assert (await on_menu(client))["is_available"] is False
    assert (await asks(client, 1)).status_code == 409
    assert "Sold out" in flow.told("owner")
    news = (await client.get("/v1/me/notifications", params={"app": "shop"}, headers=auth("owner"))).json()
    told = next(n for n in news if n["title"] == "Sold out")
    assert (told["data"]["about"], told["data"]["restaurant_id"]) == ("menu", SHOP)
    # Told twice (events repeat), it takes its share once.
    await count(client, 5)
    await container.stock.take({"order_id": order["id"]})
    assert (await container.repos.items.get(DRINK)).stock_left == 5
    assert "stock_taken" not in await flow.get(order["id"])


async def test_a_new_price_does_not_bring_back_what_was_sold_meanwhile(flow, client, container, monkeypatch):
    await count(client, 2)
    before, really = await container.repos.items.get(DRINK), container.repos.items.update

    async def slowly(item_id, fields):
        """While the shop saves the new price, somebody orders the last two."""
        monkeypatch.setattr(container.repos.items, "update", really)
        await flow.paid_order(**drinks(2))
        await really(item_id, fields)

    monkeypatch.setattr(container.repos.items, "update", slowly)
    r = await client.put(
        f"/v1/partner/restaurants/{SHOP}/items/{DRINK}",
        json={"category_id": before.category_id, "name": "Chapman, large", "price_kobo": 260_000},
        headers=auth("owner"),
    )
    assert r.status_code == 200, r.text
    after = await container.repos.items.get(DRINK)
    assert (after.name, after.price_kobo) == ("Chapman, large", 260_000)
    assert (after.stock_left, after.is_available) == (0, False)
    assert "large" in after.search_keywords


async def test_what_is_called_off_comes_back(flow, client, container):
    await count(client, 2)
    order = await flow.paid_order(**drinks(2))
    assert (await on_menu(client))["is_available"] is False
    r = await client.post(
        f"/v1/orders/{order['id']}/cancel", json={"reason": "Too slow"}, headers=auth("customer")
    )
    assert r.status_code == 200, r.text
    item = await container.repos.items.get(DRINK)
    assert (item.stock_left, item.is_available) == (2, True)
    await container.stock.give_back({"order_id": order["id"]})
    assert (await container.repos.items.get(DRINK)).stock_left == 2


async def test_what_the_shop_says_is_gone_does_not(flow, client, container):
    await count(client, 6)
    order = await flow.paid_order(**drinks(2))
    r = await client.post(
        f"/v1/partner/restaurants/{SHOP}/orders/{order['id']}/reject",
        json={"reason": "No more of it", "sold_out_item_ids": [DRINK]},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text
    item = await container.repos.items.get(DRINK)
    assert (item.stock_left, item.is_available) == (0, False)


async def test_a_dish_that_was_cooked_does_not_come_back(flow, client, container):
    await count(client, 6)
    order = await flow.paid_order(**drinks(2))
    await flow.accept(order["id"])
    await flow.ready(order["id"])
    r = await client.post(
        f"/v1/admin/orders/{order['id']}/transition",
        json={"to": "refund_pending", "reason": "No rider for hours"},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    assert (await container.repos.items.get(DRINK)).stock_left == 4


async def test_two_people_pay_for_the_last_one(flow, client, container):
    await count(client, 1)
    first, second = await flow.order(**drinks(1)), await flow.order("customer2", **drinks(1))

    async def pay(order: dict, who: str) -> str:
        r = await client.post(f"/v1/orders/{order['id']}/checkout", json={}, headers={**auth(who), **idem()})
        assert r.status_code == 200, r.text
        return r.json()["reference"]

    refs = [await pay(first, "customer"), await pay(second, "customer2")]
    await asyncio.gather(
        *(client.post(f"/v1/dev/sandbox-checkout/{ref}/complete?outcome=success") for ref in refs)
    )
    assert (await container.repos.items.get(DRINK)).stock_left == 0
    taken = sorted([(await flow.doc(o["id"])).stock_taken[DRINK] for o in (first, second)])
    assert taken == [0, 1]
    [late] = [o for o in (first, second) if (await flow.doc(o["id"])).stock_taken[DRINK] == 0]
    assert f"Check order {late['short_code']}" in flow.told("owner")


async def test_nobody_starts_paying_for_what_is_gone(flow, client):
    await count(client, 2)
    order = await flow.order(**drinks(2))
    await count(client, 1)
    r = await client.post(
        f"/v1/orders/{order['id']}/checkout", json={}, headers={**auth("customer"), **idem()}
    )
    assert (r.status_code, r.json()["error"]["code"]) == (409, "no_longer_available")
    assert "has only 1 of" in r.json()["error"]["message"]


async def test_the_shop_restocks(client, container):
    await count(client, 0)
    assert (await on_menu(client))["is_available"] is False
    r = await client.put(
        f"/v1/partner/restaurants/{SHOP}/items/{DRINK}",
        json={**(await on_menu(client)), "stock_left": 12},
        headers=auth("owner"),
    )
    assert r.status_code == 200, r.text
    assert (r.json()["stock_left"], r.json()["is_available"]) == (12, True)
    # "There is more of it", without a number: the count is over.
    await count(client, 0)
    r = await client.patch(
        f"/v1/partner/restaurants/{SHOP}/items/{DRINK}/availability",
        json={"available": True},
        headers=auth("kitchen"),
    )
    assert (r.json()["stock_left"], r.json()["is_available"]) == (None, True)
    assert (await on_menu(client))["is_available"] is True


@pytest.mark.parametrize(("left", "status"), [(-1, 422), (100_001, 422), ("many", 422), (None, 200)])
async def test_numbers_that_make_no_sense(client, left, status):
    assert (await count(client, left)).status_code == status


async def test_only_the_shop_counts(client):
    for who in ("customer", "rider1"):
        assert (await count(client, 3, who=who)).status_code == 403, who


async def test_the_spreadsheet_has_the_number(client, container):
    item = await container.repos.items.get(DRINK)
    categories = {c.id: c.name for c in await container.repos.get_menu_categories(SHOP)}
    row = f"{categories[item.category_id]},{item.name},{item.price_kobo // 100},{item.unit_label or ''}"

    async def send(number: str, apply: bool = True) -> dict:
        r = await client.post(
            f"/v1/partner/restaurants/{SHOP}/menu/import",
            json={"csv": f"category,name,price,size,number left\n{row},{number}\n", "apply": apply},
            headers=auth("owner"),
        )
        assert r.status_code == 200, r.text
        return r.json()

    done = await send("24")
    assert done["rows"][0]["changes"] == ["number left"], done
    assert (await container.repos.items.get(DRINK)).stock_left == 24
    assert (await send(""))["unchanged"] == 1  # empty: as it was
    assert (await send("a few", apply=False))["errors"] == 1
