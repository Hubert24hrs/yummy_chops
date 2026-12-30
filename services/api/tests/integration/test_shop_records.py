"""How shops are doing (ADR-0043): what a shop sees of itself, the score our team sees, and leaving an order out. And the
shop's own switches: a pause, and what has run out."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from test_refund_journeys import ask, books, decide

from conftest import ADDRESS, LEKKI, PRINCIPALS, auth
from gudmeal_api.domain.hours import LAGOS
from gudmeal_api.domain.models import Review, ShopRecord
from gudmeal_api.domain.order_state import OrderStatus

SHOP = "r-jollof-junction"
DRINK = "r-jollof-junction-drink-0"


async def analytics(client, who="owner") -> dict:
    r = await client.get(f"/v1/partner/restaurants/{SHOP}/analytics?days=7", headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def record(client, who="admin", **params) -> dict:
    r = await client.get(f"/v1/admin/restaurants/{SHOP}/record", params=params, headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def reject(client, order: dict, reason="The gas is finished", **more) -> None:
    r = await client.post(
        f"/v1/partner/restaurants/{SHOP}/orders/{order['id']}/reject",
        json={"reason": reason, **more},
        headers=auth("owner"),
    )
    assert r.status_code == 200, r.text


async def leave_out(
    client, order_id: str, excluded=True, reason="The whole street had no power", who="admin"
):
    return await client.put(
        f"/v1/admin/orders/{order_id}/score-exclusion",
        json={"excluded": excluded, "reason": reason},
        headers=auth(who),
    )


# ================================================================================================ figures
async def test_a_shop_sees_its_own_figures_but_no_score(flow, client, container):
    await flow.deliver((await flow.paid_order())["id"], "customer")
    await reject(client, await flow.paid_order("customer2"))
    mind_changed = await flow.paid_order("customer")
    r = await client.post(
        f"/v1/orders/{mind_changed['id']}/cancel",
        json={"reason": "Changed my mind"},
        headers=auth("customer"),
    )
    assert r.status_code == 200, r.text
    seen = await analytics(client)
    assert seen["orders"] == {
        "received": 3,
        "accepted": 1,
        "rejected": 1,
        "unanswered": 0,
        "called_off": 0,
        "cancelled_by_customers": 1,
        "sold_out": 0,
        "late": 0,
        "completed": 1,
        "wrong": 0,
        "not_counted": 0,
    }
    assert seen["acceptance_rate"] == 0.5  # what the customer cancelled is not the shop's doing
    assert seen["late_tolerance_minutes"] == 5  # what "late" means, as our team set it
    assert seen["reasons"] == [{"text": "The gas is finished", "count": 1}]
    assert "reliability" not in seen and "score" not in seen
    assert seen["orders_completed"] == 1 and seen["gross_sales_kobo"] > 0  # as before
    platform = (await client.get("/v1/admin/analytics?days=7", headers=auth("admin"))).json()
    assert platform["acceptance_rate"] == 0.5


async def test_a_shop_reads_what_customers_said_but_not_who(flow, client, container):
    before = await container.repos.restaurants.get(SHOP)
    order = await flow.paid_order()
    await flow.deliver(order["id"], "customer")
    r = await client.post(
        f"/v1/orders/{order['id']}/review",
        json={"food_rating": 4, "delivery_rating": 5, "comment": "Lovely, but cold"},
        headers=auth("customer"),
    )
    assert r.status_code in (200, 201), r.text
    await client.post(
        "/v1/support/tickets",
        json={"category": "quality", "description": "The rice was cold", "order_id": order["id"]},
        headers=auth("customer"),
    )
    seen = await analytics(client)
    assert seen["complaints"] == {"quality": 1}
    [said] = seen["reviews"]
    assert (said["stars"], said["comment"]) == (4, "Lovely, but cold")
    assert set(said) == {"stars", "comment", "at"}
    shop = await container.repos.restaurants.get(SHOP)
    assert shop.rating_sum == round(before.rating * before.rating_count) + 4  # kept from now on
    assert seen["rating_count"] == shop.rating_count == before.rating_count + 1


async def test_the_sales_fit_the_earnings_also_while_a_customer_complains(flow, client, container):
    """An order with an open complaint was sold and paid for: its earnings were counted, but not the sale."""
    for complains in (False, True):
        order = await flow.paid_order()
        await flow.deliver(order["id"], "customer")
        if complains:
            r = await client.post(
                f"/v1/orders/{order['id']}/dispute", json={"reason": "It came cold"}, headers=auth("customer")
            )
            assert r.status_code == 200, r.text
    assert (await flow.get(order["id"]))["status"] == "disputed"
    seen = await analytics(client)
    assert seen["orders_completed"] == seen["orders"]["completed"] == 2
    assert seen["gross_sales_kobo"] - seen["commission_kobo"] == seen["net_earnings_kobo"] > 0


@pytest.mark.parametrize("whose_cost", ["restaurant", "platform"])
async def test_our_commission_is_what_the_books_still_have_of_it(flow, client, whose_cost):
    """Our commission goes back with a refund that the shop bears, and stays with one that we bear."""
    order = await flow.paid_order()
    await flow.deliver(order["id"], "customer")
    booked = (await books(client))["revenue:commission"]
    whole = order["breakdown"]["total_kobo"]
    r = await ask(
        client, order["id"], reason_code="wrong_item", refund_amount_kobo=whole, liability=whose_cost
    )
    assert r.status_code == 200, r.text
    [refund] = (await client.get("/v1/admin/refunds", headers=auth("finance"))).json()
    if refund["status"] == "requested":
        assert (await decide(client, refund["id"])).status_code == 200
    seen = (await client.get("/v1/admin/analytics?days=7", headers=auth("admin"))).json()
    assert seen["commission_kobo"] == (0 if whose_cost == "restaurant" else booked)
    assert seen["commission_kobo"] == (await books(client)).get("revenue:commission", 0)
    assert seen["gross_sales_kobo"] == order["breakdown"]["subtotal_kobo"]


async def test_a_refund_that_the_shop_pays_makes_an_order_wrong(flow, client, container):
    order = await flow.paid_order()
    await flow.deliver(order["id"], "customer")
    assert (await record(client))["figures"]["orders"]["wrong"] == 0
    ticket = (
        await client.post(
            "/v1/support/tickets",
            json={"category": "missing_item", "order_id": order["id"], "lines": [{"line": 0, "quantity": 1}]},
            headers=auth("customer"),
        )
    ).json()
    line = (await flow.get(order["id"]))["lines"][0]
    r = await client.patch(
        f"/v1/admin/support/tickets/{ticket['id']}",
        json={
            "status": "resolved",
            "resolution": "We give you the money for it back.",
            "refund_amount_kobo": line["unit_price_kobo"],
            "refund_liability": "restaurant",
            "reason_code": "missing_item",
            "lines": [{"line": 0, "quantity": 1}],
        },
        headers=auth("admin"),
    )
    assert r.status_code == 200, r.text
    assert (await record(client))["figures"]["orders"]["wrong"] == 0  # asked for, not agreed to
    r = await client.post(
        f"/v1/admin/refunds/{r.json()['refund']['id']}/decision",
        json={"approve": True},
        headers=auth("finance"),
    )
    assert r.status_code == 200, r.text
    found = await record(client)
    assert found["figures"]["orders"]["wrong"] == 1 and found["figures"]["correct_rate"] == 0
    [counted] = [row for row in found["counted"] if "wrong" in row["why"]]
    assert counted["order_id"] == order["id"] and counted["text"]
    # What it earned is what our books say, less what it gave back.
    earned = (await flow.doc(order["id"])).settlement.restaurant_earning_kobo
    seen = (await analytics(client))["net_earnings_kobo"]
    assert 0 < seen < earned and seen == (await books(client))[f"liability:restaurant:{SHOP}"]


# ================================================================================================ the team
async def test_the_team_sees_every_order_behind_the_score_and_can_leave_one_out(flow, client, container):
    good, bad = await flow.paid_order(), await flow.paid_order("customer2")
    await flow.deliver(good["id"], "customer")
    await reject(client, bad)
    found = await record(client)
    assert found["reliability"]["score"] is None and found["reliability"]["orders"] == 2  # too few to say
    [row] = found["counted"]
    assert (row["order_id"], row["code"], row["why"]) == (bad["id"], bad["short_code"], ["rejected"])
    assert row["reason"] == "The gas is finished" and row["not_counted"] is None

    assert (await leave_out(client, bad["id"], reason="")).status_code == 422  # a reason is needed
    assert (await leave_out(client, bad["id"], who="owner")).status_code == 403
    r = await leave_out(client, bad["id"])
    assert r.status_code == 200 and r.json()["not_counted"]["by"] == PRINCIPALS["admin"].uid
    found = await record(client)
    assert found["figures"]["acceptance_rate"] == 1 and found["figures"]["orders"]["not_counted"] == 1
    [row] = found["counted"]  # still listed, with who left it out and why
    assert row["not_counted"]["reason"] == "The whole street had no power"
    assert (await analytics(client))["acceptance_rate"] == 1  # the shop's own page agrees

    assert (await leave_out(client, bad["id"], excluded=False, reason="")).status_code == 200
    assert (await record(client))["figures"]["acceptance_rate"] == 0.5
    log = (await client.get("/v1/admin/audit?limit=20", headers=auth("admin"))).json()
    rows = log["items"] if isinstance(log, dict) else log
    assert {"order.left_out_of_score", "order.counts_again"} <= {row["action"] for row in rows}


async def test_a_complaint_about_an_order_that_was_left_out_does_not_count(flow, client, container):
    mine, other = await flow.paid_order(), await flow.paid_order("customer2")
    for order, who in ((mine, "customer"), (other, "customer2")):
        await flow.deliver(order["id"], who)
        about = {"category": "quality", "order_id": order["id"], "description": "The rice was cold"}
        r = await client.post("/v1/support/tickets", json=about, headers=auth(who))
        assert r.status_code == 201, r.text
    kept = container.records.kept
    assert (await record(client))["complaints"] == (await analytics(client))["complaints"] == {"quality": 2}
    assert (await leave_out(client, mine["id"])).status_code == 200
    assert (await record(client))["complaints"] == (await analytics(client))["complaints"] == {"quality": 1}
    assert (await kept())[SHOP].complaints == 1  # what the list of shops shows
    assert (await leave_out(client, mine["id"], excluded=False, reason="")).status_code == 200
    assert (await record(client))["complaints"] == {"quality": 2} and (await kept())[SHOP].complaints == 2


async def test_only_those_who_manage_shops_see_a_record(client):
    for who, status in (("customer", 403), ("owner", 403), ("support", 403), ("admin", 200)):
        r = await client.get(f"/v1/admin/restaurants/{SHOP}/record", headers=auth(who))
        assert r.status_code == status, who
    r = await client.get("/v1/admin/restaurants/no-such-shop/record", headers=auth("admin"))
    assert r.status_code == 404


async def test_every_night_the_list_gets_new_scores(flow, client, container):
    orders = [await flow.paid_order(who) for who in ("customer", "customer2")]
    for order, who in zip(orders, ("customer", "customer2"), strict=True):
        await flow.deliver(order["id"], who)
    await flow.limits(reliability={"min_orders": 2})
    before = (await client.get("/v1/admin/restaurants", headers=auth("admin"))).json()
    assert all(row["reliability"] is None for row in before)
    complaint = {"category": "missing_item", "description": "The plantain was not in the bag"}
    r = await client.post(
        "/v1/support/tickets", json={**complaint, "order_id": orders[0]["id"]}, headers=auth("customer")
    )
    assert r.status_code == 201, r.text
    r = await client.post("/internal/jobs/daily-check", headers={"X-Internal-Token": "test-internal-secret"})
    assert r.status_code == 200, r.text
    assert r.json()["shop_records"] > 5
    rows = {r["id"]: r for r in (await client.get("/v1/admin/restaurants", headers=auth("admin"))).json()}
    assert rows[SHOP]["reliability"]["score"] >= 90 and rows[SHOP]["reliability"]["orders"] == 2
    assert rows[SHOP]["reliability"]["complaints"] == 1  # to compare shops by
    assert rows[SHOP]["name"] == "Jollof Junction"  # and everything it had before


async def test_customers_are_told_what_a_shop_really_needs(flow, client, container):
    """It says 20 minutes and usually needs 41. Before they order, customers hear the truth; the shop's own words stay."""
    here = {"lat": LEKKI["lat"], "lng": LEKKI["lng"]}
    job = {"url": "/internal/jobs/daily-check", "headers": {"X-Internal-Token": "test-internal-secret"}}

    async def shown() -> dict[str, int]:
        page = (await client.get(f"/v1/restaurants/{SHOP}", params=here)).json()
        near = (await client.get("/v1/restaurants", params=here)).json()
        card = next(r for r in near if r["id"] == SHOP)
        return {
            "page": page["avg_prep_minutes"],
            "card": card["eta_minutes"],
            "basket": (await flow.quote())["eta_minutes"],
        }

    before = await shown()
    shop = await container.repos.restaurants.get(SHOP)
    assert (before["page"], shop.measured_prep_minutes) == (shop.avg_prep_minutes, None)
    order = await flow.doc((await flow.paid_order())["id"])
    now = datetime.now(UTC)

    async def cooked(times: int, minutes: float) -> None:
        for n in range(times):
            taken = now - timedelta(days=2, hours=n)
            done = order.model_copy(
                update={
                    "id": f"cooked-{minutes}-{n}",
                    "created_at": taken,
                    "submitted_at": taken,
                    "accepted_at": taken,
                    "ready_at": taken + timedelta(minutes=minutes),
                    "completed_at": taken + timedelta(hours=2),
                    "settled_at": taken + timedelta(hours=2),
                    "status": OrderStatus.COMPLETED,
                }
            )
            await container.repos.orders.save(done)

    await cooked(9, 40.2)
    assert (await client.post(**job)).status_code == 200
    assert await shown() == before  # nine orders say little
    await cooked(2, 40.3)
    assert (await client.post(**job)).status_code == 200
    longer = 41 - shop.avg_prep_minutes
    assert await shown() == {**{k: before[k] + longer for k in ("card", "basket")}, "page": 41}
    own = (await client.get("/v1/partner/restaurants", headers=auth("owner"))).json()
    mine = next(m["restaurant"] for m in own if m["restaurant"]["id"] == SHOP)
    assert (mine["avg_prep_minutes"], mine["measured_prep_minutes"]) == (shop.avg_prep_minutes, 41)
    # One that is ready before the time it says (or presses Ready at once) promises nothing with that.
    await cooked(30, 1.0)
    assert (await client.post(**job)).status_code == 200
    assert (await container.repos.restaurants.get(SHOP)).measured_prep_minutes == 1
    assert await shown() == before


async def test_a_low_score_moves_a_shop_down_only_when_the_team_wants_it(flow, client, container):
    async def names() -> list[str]:
        r = await client.get("/v1/restaurants?vertical=food&city=lagos", headers=auth("customer"))
        return [card["id"] for card in r.json()]

    first = (await names())[0]
    await container.repos.shop_records.save(ShopRecord(id=first, score=30, orders=40, at=datetime.now(UTC)))
    assert (await names())[0] == first  # off, unless somebody switches it on
    await flow.limits(reliability={"affects_listing": True, "low_score": 60})
    listed = await names()
    assert listed[-1] == first or listed.index(first) > 0
    assert first in listed  # never hidden


# ================================================================================================ the shop's switches
async def pause(client, minutes=None, accepting=False, who="kitchen"):
    body = {"accepting": accepting} | ({"minutes": minutes} if minutes else {})
    return await client.put(f"/v1/partner/restaurants/{SHOP}/accepting", json=body, headers=auth(who))


async def test_a_pause_ends_by_itself(flow, client, container):
    r = await pause(client, 30)
    assert r.status_code == 200, r.text
    assert r.json()["is_accepting_orders"] is False and r.json()["paused_until"]
    card = (await client.get(f"/v1/restaurants/{SHOP}")).json()["restaurant"]
    assert card["is_accepting_orders"] is False and card["paused_until"] == r.json()["paused_until"]
    r = await client.post(
        "/v1/quotes",
        json={
            "restaurant_id": SHOP,
            "lines": [{"item_id": DRINK, "quantity": 1}],
            "fulfillment": "delivery",
            "delivery_address": ADDRESS,
        },
        headers=auth("customer"),
    )
    assert r.status_code == 409 and "It takes them again" in r.text
    await container.repos.restaurants.update(SHOP, {"paused_until": datetime.now(UTC) - timedelta(minutes=1)})
    card = (await client.get(f"/v1/restaurants/{SHOP}")).json()["restaurant"]
    assert card["is_accepting_orders"] is True and card["paused_until"] is None
    await flow.paid_order()  # and orders go through again


async def test_closed_is_closed_until_the_shop_opens(client, container):
    assert (await pause(client, 30)).status_code == 200
    closed = await pause(client)
    assert closed.json()["is_accepting_orders"] is False and closed.json()["paused_until"] is None
    r = await pause(client, 15)
    assert r.status_code == 422  # a closed shop can't be "paused" into opening by itself
    assert (await pause(client, 45)).status_code == 422  # one of the offered times
    assert (await pause(client, accepting=True)).json()["is_accepting_orders"] is True


async def test_the_shop_reads_whether_it_is_open_now(client, container):
    """A shop outside its hours saw "Accepting orders", while customers saw it closed."""

    async def seen(who: str) -> list[tuple]:
        mine = (await client.get("/v1/partner/restaurants", headers=auth(who))).json()
        menu = (await client.get(f"/v1/partner/restaurants/{SHOP}/menu", headers=auth(who))).json()
        shops = [next(m["restaurant"] for m in mine if m["restaurant"]["id"] == SHOP), menu["restaurant"]]
        shops.append(
            (await client.get(f"/v1/restaurants/{SHOP}")).json()["restaurant"]
        )  # as customers see it
        return [(s["is_open"], s["next_opening_at"], s["is_accepting_orders"]) for s in shops]

    async def hours(first: datetime, last: datetime, **more) -> None:
        day = {"open": f"{first.astimezone(LAGOS):%H:%M}", "close": f"{last.astimezone(LAGOS):%H:%M}"}
        weekly = {str(i): [day] for i in range(7)}
        await container.repos.restaurants.update(SHOP, {"opening_hours": {"weekly": weekly, **more}})

    now = datetime.now(UTC)
    await hours(now - timedelta(hours=2), now + timedelta(hours=2))
    assert await seen("kitchen") == [(True, None, True)] * 3
    await hours(now + timedelta(hours=2), now + timedelta(hours=4))
    for shown in (closed := await seen("owner")):
        assert (shown[0], shown[2]) == (False, True) and closed[0] == shown
        opens = datetime.fromisoformat(shown[1])
        assert timedelta(minutes=118) < opens - now <= timedelta(hours=2)
    days = [f"{(now + timedelta(days=n)).astimezone(LAGOS):%Y-%m-%d}" for n in range(-1, 9)]
    await hours(now - timedelta(hours=2), now + timedelta(hours=2), closed_dates=days)
    assert await seen("owner") == [(False, None, True)] * 3


async def test_kitchen_staff_switch_off_a_choice(flow, client, container):
    group_id, choice_id = await first_choice(container)
    url = f"/v1/partner/restaurants/{SHOP}/option-groups/{group_id}/choices/{choice_id}"
    r = await client.patch(url, json={"available": False}, headers=auth("kitchen"))
    assert r.status_code == 200, r.text
    choices = {c["id"]: c for c in r.json()["choices"]}
    assert choices[choice_id]["is_available"] is False and choices[choice_id]["sold_out_until"] is None
    assert all(c["is_available"] for c in choices.values() if c["id"] != choice_id)
    menu = (await client.get(f"/v1/restaurants/{SHOP}")).json()
    shown = {c["id"]: c for c in menu["option_groups"][group_id]["choices"]}
    assert shown[choice_id]["is_available"] is False

    r = await client.patch(url, json={"available": False, "until": "today"}, headers=auth("kitchen"))
    assert {c["id"]: c for c in r.json()["choices"]}[choice_id]["sold_out_until"]
    r = await client.patch(url, json={"available": True}, headers=auth("kitchen"))
    assert {c["id"]: c for c in r.json()["choices"]}[choice_id]["is_available"] is True

    assert (await client.patch(url, json={"available": True}, headers=auth("customer"))).status_code == 403
    wrong = f"/v1/partner/restaurants/{SHOP}/option-groups/{group_id}/choices/none"
    assert (await client.patch(wrong, json={"available": True}, headers=auth("owner"))).status_code == 404


async def first_choice(container) -> tuple[str, str]:
    groups = await container.repos.list_option_groups(SHOP)
    group = next(iter(groups.values()))
    return group.id, group.choices[0].id


async def test_sold_out_for_today_is_back_tomorrow(flow, client, container):
    url = f"/v1/partner/restaurants/{SHOP}/items/{DRINK}/availability"
    r = await client.patch(url, json={"available": False, "until": "today"}, headers=auth("kitchen"))
    assert r.status_code == 200 and r.json()["is_available"] is False and r.json()["sold_out_until"]
    item = await container.repos.items.get(DRINK)
    assert not item.is_available
    await container.repos.items.update(DRINK, {"sold_out_until": datetime.now(UTC) - timedelta(hours=1)})
    assert (await container.repos.items.get(DRINK)).is_available
    # It runs out again, and this time nobody said for how long: the old end must not bring it back.
    order = await flow.paid_order(lines=[{"item_id": DRINK, "quantity": 1}])
    await reject(client, order, sold_out_item_ids=[DRINK])
    item = await container.repos.items.get(DRINK)
    assert not item.is_available and item.sold_out_until is None


async def test_a_shop_says_how_expensive_it_is(client):
    r = await client.patch(
        f"/v1/partner/restaurants/{SHOP}/settings", json={"price_level": 3}, headers=auth("owner")
    )
    assert r.status_code == 200 and r.json()["price_level"] == 3
    r = await client.patch(
        f"/v1/partner/restaurants/{SHOP}/settings", json={"price_level": 5}, headers=auth("owner")
    )
    assert r.status_code == 422


async def test_old_reviews_are_shown_without_their_customers(container, client):
    await container.repos.reviews.save(
        Review(
            id="old",
            order_id="old",
            restaurant_id=SHOP,
            customer_id="somebody",
            food_rating=2,
            comment="Too salty",
            created_at=datetime.now(UTC),
        )
    )
    assert "somebody" not in str(await analytics(client))
