"""Shops put their menu on Yummy Chops: item photos and a whole list from a spreadsheet (ADR-0034)."""

from __future__ import annotations

import base64

from conftest import PRINCIPALS, auth

SHOP = "r-jollof-junction"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x01" * 64


async def first_item(client) -> dict:
    menu = (await client.get(f"/v1/partner/restaurants/{SHOP}/menu", headers=auth("owner"))).json()
    return menu["items"][0]


async def test_a_shop_adds_a_photo_that_everyone_can_see(client):
    item = await first_item(client)
    r = await client.post(
        f"/v1/partner/restaurants/{SHOP}/items/{item['id']}/photo",
        json={"data": "data:image/png;base64," + base64.b64encode(PNG).decode()},
        headers=auth("owner"),
    )
    assert r.status_code == 200, r.text
    url = r.json()["image_url"]
    assert "/v1/media/public/restaurants/" in url
    # Customers (signed in or not) load it, and it can be cached for a long time.
    pic = await client.get(url.split("://", 1)[1].split("/", 1)[1].join(["/", ""]))
    assert pic.status_code == 200
    assert pic.content == PNG
    assert pic.headers["content-type"] == "image/png"
    assert "immutable" in pic.headers["cache-control"]
    # The menu shows it; a new photo gets a new address, so no cache shows the old one.
    menu = (await client.get(f"/v1/partner/restaurants/{SHOP}/menu", headers=auth("owner"))).json()
    assert any(i.get("image_url") == url for i in menu["items"])
    r2 = await client.post(
        f"/v1/partner/restaurants/{SHOP}/items/{item['id']}/photo",
        json={"data": base64.b64encode(JPEG).decode()},
        headers=auth("owner"),
    )
    assert r2.json()["image_url"] != url
    assert r2.json()["image_url"].endswith(".jpg")
    # Taking it off.
    r3 = await client.delete(
        f"/v1/partner/restaurants/{SHOP}/items/{item['id']}/photo", headers=auth("owner")
    )
    assert r3.json()["image_url"] is None


async def test_only_pictures_from_the_shops_own_staff_are_accepted(client):
    item = await first_item(client)
    path = f"/v1/partner/restaurants/{SHOP}/items/{item['id']}/photo"
    pdf = {"data": base64.b64encode(b"%PDF-1.4 hello").decode()}
    assert (await client.post(path, json=pdf, headers=auth("owner"))).status_code == 422
    png = {"data": base64.b64encode(PNG).decode()}
    assert (await client.post(path, json=png, headers=auth("other_owner"))).status_code == 403
    assert (await client.post(path, json=png, headers=auth("customer"))).status_code == 403


async def test_media_serves_only_public_shop_pictures(client, container):
    await container.menu_tools.files.put("applications/u1/kyc/selfie.jpg", JPEG, "image/jpeg")
    assert (await client.get("/v1/media/applications/u1/kyc/selfie.jpg")).status_code == 404
    assert (
        await client.get("/v1/media/public/restaurants/../../applications/u1/kyc/selfie.jpg")
    ).status_code == 404
    assert (await client.get("/v1/media/public/restaurants/nothing.png")).status_code == 404


SHEET = """category,name,price,size,brand,description,available,tags
Drinks,Table water,"2,300",75 cl x 12,Eva,A pack of 12,yes,water
Drinks,Malt drink,₦450.50,33 cl,,,,
Groceries,Long grain rice,18500,5 kg,Mama Gold,,no,"rice, grains"
"""


async def test_a_spreadsheet_is_previewed_then_imported_then_updates_prices(client):
    url = f"/v1/partner/restaurants/{SHOP}/menu/import"
    preview = (await client.post(url, json={"csv": SHEET}, headers=auth("owner"))).json()
    assert preview["applied"] is False
    assert (preview["created"], preview["updated"], preview["errors"]) == (3, 0, 0)
    assert preview["new_categories"] == ["Groceries"]  # the shop already has Drinks
    assert [r["price_kobo"] for r in preview["rows"]] == [230_000, 45_050, 1_850_000]
    before = (await client.get(f"/v1/partner/restaurants/{SHOP}/menu", headers=auth("owner"))).json()
    assert not any(i["name"] == "Table water" for i in before["items"])  # a preview changes nothing

    done = (await client.post(url, json={"csv": SHEET, "apply": True}, headers=auth("owner"))).json()
    assert done["applied"] is True
    menu = (await client.get(f"/v1/partner/restaurants/{SHOP}/menu", headers=auth("owner"))).json()
    items = {i["name"]: i for i in menu["items"]}
    cats = {c["id"]: c["name"] for c in menu["categories"]}
    assert items["Table water"]["price_kobo"] == 230_000
    assert items["Table water"]["unit_label"] == "75 cl x 12"
    assert items["Table water"]["brand"] == "Eva"
    assert cats[items["Long grain rice"]["category_id"]] == "Groceries"
    assert items["Long grain rice"]["is_available"] is False
    assert items["Long grain rice"]["tags"] == ["rice", "grains"]

    # The same sheet again with a new price: one update, nothing doubled.
    again = SHEET.replace("18500", "19000")
    result = (await client.post(url, json={"csv": again, "apply": True}, headers=auth("owner"))).json()
    assert (result["created"], result["updated"], result["unchanged"]) == (0, 1, 2)
    assert result["rows"][2]["changes"] == ["price"]
    menu = (await client.get(f"/v1/partner/restaurants/{SHOP}/menu", headers=auth("owner"))).json()
    rice = [i for i in menu["items"] if i["name"] == "Long grain rice"]
    assert len(rice) == 1 and rice[0]["price_kobo"] == 1_900_000


async def test_a_sheet_with_a_bad_row_changes_nothing_and_says_which_row(client):
    url = f"/v1/partner/restaurants/{SHOP}/menu/import"
    bad = (
        "Category;Product name;Price\nDrinks;Zobo;abc\nDrinks;Chapman;1200\nDrinks;Chapman;1300\n;Kunu;500\n"
    )
    result = (await client.post(url, json={"csv": bad, "apply": True}, headers=auth("owner"))).json()
    assert result["applied"] is False
    errors = {r["row"]: r["error"] for r in result["rows"] if r["action"] == "error"}
    assert set(errors) == {2, 4, 5}
    assert "not a price" in errors[2]
    assert "line 3" in errors[4]
    assert "category is empty" in errors[5]
    menu = (await client.get(f"/v1/partner/restaurants/{SHOP}/menu", headers=auth("owner"))).json()
    assert not any(i["name"] == "Tiger nut milk" for i in menu["items"])


async def test_a_sheet_without_the_headings_is_explained(client):
    url = f"/v1/partner/restaurants/{SHOP}/menu/import"
    r = await client.post(url, json={"csv": "Zobo,500\n"}, headers=auth("owner"))
    assert r.status_code == 422
    assert "template" in r.text
    assert (await client.post(url, json={"csv": SHEET}, headers=auth("other_owner"))).status_code == 403
    template = await client.get("/v1/partner/menu-template.csv", headers=auth("owner"))
    assert template.text.startswith("category,name,price")


async def test_kitchen_staff_cannot_change_the_menu(client):
    url = f"/v1/partner/restaurants/{SHOP}/menu/import"
    assert (await client.post(url, json={"csv": SHEET}, headers=auth("kitchen"))).status_code == 403


async def test_a_restaurants_sheet_says_what_kind_of_dish_it_is_and_who_can_eat_it(client):
    """Every row of a restaurant's sheet became a main dish: the planner offered two bottles of water as dinner for two
    (audit of 24 December 2026). Allergens and diets had no column at all."""
    url = f"/v1/partner/restaurants/{SHOP}/menu/import"
    sheet = (
        "category,name,price,type,serves,allergens,suitable for\n"
        "Soft drinks,Table water,300,,,,\n"
        'Desserts,Banana bread,1200,,,"gluten, egg",vegetarian\n'
        'Family meals,Party jollof tray,18000,main,4,,"halal, gluten free"\n'
        "Sides,Fried plantain,900,,,,vegan\n"
        "Specials,Chapman jug,2500,drink,,,\n"
    )
    done = (await client.post(url, json={"csv": sheet, "apply": True}, headers=auth("owner"))).json()
    assert done["applied"] is True, done
    menu = (await client.get(f"/v1/partner/restaurants/{SHOP}/menu", headers=auth("owner"))).json()
    items = {i["name"]: i for i in menu["items"]}
    kinds = {name: items[name]["kind"] for name in ("Table water", "Banana bread", "Party jollof tray")}
    assert kinds == {"Table water": "drink", "Banana bread": "dessert", "Party jollof tray": "main"}
    assert items["Fried plantain"]["kind"] == "side" and items["Chapman jug"]["kind"] == "drink"
    assert items["Party jollof tray"]["serves"] == 4
    assert items["Banana bread"]["allergens"] == ["gluten", "egg"]
    assert items["Party jollof tray"]["dietary"] == ["halal", "gluten_free"]

    # A second sheet without those columns leaves them as they are.
    again = "category,name,price\nDesserts,Banana bread,1300\n"
    result = (await client.post(url, json={"csv": again, "apply": True}, headers=auth("owner"))).json()
    assert result["rows"][0]["changes"] == ["price"]
    menu = (await client.get(f"/v1/partner/restaurants/{SHOP}/menu", headers=auth("owner"))).json()
    bread = next(i for i in menu["items"] if i["name"] == "Banana bread")
    assert (bread["kind"], bread["allergens"]) == ("dessert", ["gluten", "egg"])

    wrong = "category,name,price,type,serves\nMains,Rice,900,dish,\nMains,Beans,900,,many\n"
    result = (await client.post(url, json={"csv": wrong}, headers=auth("owner"))).json()
    assert [r["action"] for r in result["rows"]] == ["error", "error"]
    assert "main, combo" in result["rows"][0]["error"] and "serves" in result["rows"][1]["error"].lower()


# ================================================================================================ who changed what
async def on_record(client, action: str) -> list[dict]:
    """What the audit log says about our shop, the oldest first."""
    params = {"resource_type": "restaurant", "resource_id": SHOP}
    r = await client.get("/v1/admin/audit", params=params, headers=auth("ops"))
    assert r.status_code == 200, r.text
    return [row for row in reversed(r.json()) if row["action"] == f"restaurant.{action}"]


async def test_who_changed_a_price_is_on_record(client):
    item = await first_item(client)
    url = f"/v1/partner/restaurants/{SHOP}/items/{item['id']}"
    body = {"category_id": item["category_id"], "name": item["name"], "price_kobo": item["price_kobo"]}
    assert (await client.put(url, json=body, headers=auth("owner"))).status_code == 200
    assert await on_record(client, "menu_item_changed") == [], "saved without a change"

    dearer = item["price_kobo"] + 50_000
    # Also when it is one of our own team, who may work in every shop.
    for who, price in (("owner", dearer), ("ops", dearer + 10_000)):
        r = await client.put(url, json=body | {"price_kobo": price}, headers=auth(who))
        assert r.status_code == 200, r.text
    first, second = await on_record(client, "menu_item_changed")
    assert [first["actor_id"], second["actor_id"]] == [PRINCIPALS["owner"].uid, PRINCIPALS["ops"].uid]
    assert first["details"]["item"] == item["name"] and first["details"]["changed"] == ["price"]
    assert (first["details"]["price_before_kobo"], first["details"]["price_kobo"]) == (
        item["price_kobo"],
        dearer,
    )

    new = body | {"name": "Zobo of the day", "price_kobo": 80_000}
    made = (
        await client.post(f"/v1/partner/restaurants/{SHOP}/items", json=new, headers=auth("owner"))
    ).json()
    r = await client.delete(f"/v1/partner/restaurants/{SHOP}/items/{made['id']}", headers=auth("owner"))
    assert r.status_code in (200, 204), r.text
    for action in ("menu_item_added", "menu_item_removed"):
        [row] = await on_record(client, action)
        assert row["details"] == {"item": "Zobo of the day", "price_kobo": 80_000}


async def test_a_whole_sheet_is_one_record_with_its_new_prices(client):
    url = f"/v1/partner/restaurants/{SHOP}/menu/import"
    await client.post(url, json={"csv": SHEET}, headers=auth("owner"))
    assert await on_record(client, "menu_imported") == [], "only a preview"
    await client.post(url, json={"csv": SHEET, "apply": True}, headers=auth("owner"))
    again = SHEET.replace("18500", "19000")
    for _ in range(2):  # the second time nothing is different any more
        await client.post(url, json={"csv": again, "apply": True}, headers=auth("owner"))
    first, second = await on_record(client, "menu_imported")
    assert first["details"] == {"items_added": 3, "items_changed": 0, "prices_changed": 0}
    rice = {"item": "Long grain rice", "price_before_kobo": 1_850_000, "price_kobo": 1_900_000}
    assert second["details"] == {
        "items_added": 0,
        "items_changed": 1,
        "prices_changed": 1,
        "prices": [rice],
    }
    assert await on_record(client, "menu_item_added") == [] == await on_record(client, "menu_item_changed")


async def test_who_closed_the_shop_or_changed_its_hours_is_on_record(client):
    shop = f"/v1/partner/restaurants/{SHOP}"

    async def accepting(who: str, **body) -> None:
        r = await client.put(f"{shop}/accepting", json=body, headers=auth(who))
        assert r.status_code == 200, r.text

    await accepting("owner", accepting=True)
    assert await on_record(client, "opened_for_orders") == [], "it was open"
    await accepting("kitchen", accepting=False, minutes=30)
    await accepting("kitchen", accepting=True)
    await accepting("ops", accepting=False)
    [paused] = await on_record(client, "paused")
    assert (paused["actor_id"], paused["details"]) == (PRINCIPALS["kitchen"].uid, {"minutes": 30})
    [opened] = await on_record(client, "opened_for_orders")
    [closed] = await on_record(client, "closed_for_orders")
    assert (opened["actor_id"], closed["actor_id"]) == (PRINCIPALS["kitchen"].uid, PRINCIPALS["ops"].uid)

    for minutes in (25, 25):
        r = await client.patch(
            f"{shop}/settings",
            json={"avg_prep_minutes": minutes, "min_order_kobo": 200_000},
            headers=auth("owner"),
        )
        assert r.status_code == 200, r.text
    [row] = await on_record(client, "settings_changed")
    assert row["details"]["changed"] == ["avg_prep_minutes", "min_order"]
    assert row["details"]["now"] == {"avg_prep_minutes": 25, "min_order_kobo": 200_000}
    assert row["details"]["before"]["avg_prep_minutes"] != 25


async def test_choices_with_a_price_are_on_record_too(client):
    url = f"/v1/partner/restaurants/{SHOP}/option-groups"
    extra = {"id": "plantain", "name": "Plantain", "price_delta_kobo": 30_000}
    group = {"name": "Extras of the day", "min_select": 0, "max_select": 1, "choices": [extra]}
    r = await client.post(url, json=group, headers=auth("owner"))
    assert r.status_code in (200, 201), r.text
    changed = group | {"choices": [extra | {"price_delta_kobo": 40_000}]}
    for _ in range(2):
        r = await client.put(f"{url}/{r.json()['id']}", json=changed, headers=auth("owner"))
        assert r.status_code == 200, r.text
    [added] = await on_record(client, "menu_choices_added")
    [row] = await on_record(client, "menu_choices_changed")
    assert added["details"]["choices_of"] == row["details"]["choices_of"] == "Extras of the day"
    before, now = [row["details"][which]["choices"][0]["price_delta_kobo"] for which in ("before", "now")]
    assert (before, now) == (30_000, 40_000)
