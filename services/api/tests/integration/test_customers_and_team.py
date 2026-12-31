"""The Command Centre's customers and the team (services/people.py)."""

from __future__ import annotations

import logging

import pytest
from test_money_fixes import refunds
from test_refund_journeys import ask, decide
from test_services_and_parcels import DROPOFF_VI, PICKUP, parcel_quote
from test_waybills import SENDER
from test_waybills import quote as waybill_quote

from conftest import PRINCIPALS, auth, idem

SEARCH = "/v1/admin/customers/search"


async def look(client, q: str, who: str = "support") -> list[dict]:
    r = await client.post(SEARCH, json={"q": q}, headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def named(client, who: str, name: str) -> None:
    r = await client.patch("/v1/me/profile", json={"display_name": name}, headers=auth(who))
    assert r.status_code == 200, r.text
    assert "search_names" not in r.json()


async def block(client, uid: str, blocked: bool, who: str = "ops", reason: str = "Three false claims"):
    return await client.put(
        f"/v1/admin/customers/{uid}/blocked", json={"blocked": blocked, "reason": reason}, headers=auth(who)
    )


# ================================================================================================ finding
async def test_a_customer_is_found_by_name_number_address_and_order(flow, client, container):
    uid = PRINCIPALS["customer"].uid
    await named(client, "customer", "Adaeze Okafor")
    await named(client, "customer2", "Ada Bello")
    order = await flow.paid_order()
    assert [r["name"] for r in await look(client, "ada")] == ["Ada Bello", "Adaeze Okafor"]
    assert [r["uid"] for r in await look(client, "okafor ada")] == [uid]
    assert [r["uid"] for r in await look(client, f"#{order['short_code'].lower()}")] == [uid]
    phone, email = "+2348030000001", "adaeze@example.com"
    await container.repos.customers.update(uid, {"phone": phone, "email": email})
    [row] = await look(client, "0803 000 0001")
    assert (row["uid"], row["phone"], row["email"], row["blocked"]) == (uid, phone, email, False)
    assert [r["uid"] for r in await look(client, " Adaeze@Example.com ")] == [uid]
    assert await look(client, "nobody at all") == []
    # The number they gave for the door is another one.
    await container.repos.orders.update(order["id"], {"customer_phone": "08055556666"})
    assert [r["uid"] for r in await look(client, "+234 805 555 6666")] == [uid]
    # Somebody without a number on their account: the one of their last order.
    theirs = await flow.paid_order("customer2")
    await container.repos.orders.update(theirs["id"], {"customer_phone": "08077778888"})
    for said in ("ada bello", theirs["short_code"]):
        assert [r["phone"] for r in await look(client, said)] == ["08077778888"], said
    page = await client.get(f"/v1/admin/customers/{theirs['customer_id']}", headers=auth("support"))
    assert page.json()["customer"]["phone"] == "08077778888"


async def test_a_profile_from_before_is_found_once_its_owner_is_back(client, container):
    uid = PRINCIPALS["customer"].uid
    await container.repos.store.set(f"customer_profiles/{uid}", {"uid": uid, "display_name": "Ngozi Eze"})
    assert await look(client, "ngozi") == []
    assert (await client.get("/v1/me/profile", headers=auth("customer"))).status_code == 200
    assert [r["uid"] for r in await look(client, "ngozi")] == [uid]


async def test_who_may_look(client):
    for who in ("customer", "owner", "rider1", "finance"):
        r = await client.post(SEARCH, json={"q": "ada"}, headers=auth(who))
        assert r.status_code == 403, who
        assert (await client.get("/v1/admin/customers/x", headers=auth(who))).status_code == 403, who
    assert (await client.get("/v1/admin/customers/nobody", headers=auth("support"))).status_code == 404


# ================================================================================================ their page
async def test_the_page_of_a_customer(flow, client, container):
    uid = PRINCIPALS["customer"].uid
    await client.patch(
        "/v1/me/profile", json={"display_name": "Adaeze", "allergens": ["peanut"]}, headers=auth("customer")
    )
    order = await flow.paid_order()
    r = await client.post(
        f"/v1/orders/{order['id']}/cancel", json={"reason": "Changed my mind"}, headers=auth("customer")
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        "/v1/support/tickets",
        json={"category": "other", "description": "Where is my money?", "order_id": order["id"]},
        headers=auth("customer"),
    )
    assert r.status_code == 201, r.text
    page = (await client.get(f"/v1/admin/customers/{uid}", headers=auth("support"))).json()
    assert page["customer"]["name"] == "Adaeze" and page["blocked"] is None
    assert page["counts"] == {"orders": 1, "completed": 0, "called_off_by_customer": 1}
    assert [o["code"] for o in page["orders"]] == [order["short_code"]]
    assert [(t["reference"], t["status_label"]) for t in page["tickets"]] == [
        (r.json()["reference"], "Waiting for our team")
    ]
    [refund] = page["refunds"]
    assert refund["order_code"] == order["short_code"]
    assert refund["amount_kobo"] == order["breakdown"]["total_kobo"]
    assert page["notices"] and {"title", "body", "read_at"} <= page["notices"][0].keys()
    assert "peanut" not in str(page)


# ================================================================================================ blocking
async def test_a_blocked_customer_places_no_new_orders(flow, client, container):
    uid = PRINCIPALS["customer"].uid
    running, unpaid, quote = await flow.paid_order(), await flow.order(), await flow.quote()
    r = await block(client, uid, True)
    assert r.status_code == 200, r.text
    assert r.json()["blocked"]["reason"] == "Three false claims"

    async def refused(url: str, body: dict) -> None:
        r = await client.post(url, json=body, headers={**auth("customer"), **idem()})
        error = r.json()["error"]
        assert (r.status_code, error["code"]) == (403, "account_blocked"), r.text
        assert "customercare@" in error["message"] and "claims" not in r.text

    await refused("/v1/orders", {"quote_id": quote["id"], "channel": "web"})
    await refused(f"/v1/orders/{unpaid['id']}/checkout", {})
    await refused("/v1/plus/subscribe", {})
    # What is paid goes on, and they can write to us.
    await flow.deliver(running["id"])
    r = await client.post(
        "/v1/support/tickets",
        json={"category": "account", "description": "Why can't I order?"},
        headers=auth("customer"),
    )
    assert r.status_code == 201, r.text
    assert "Three false claims" not in str(
        (await client.get("/v1/me/profile", headers=auth("customer"))).json()
    )

    [row] = await look(client, running["short_code"])
    assert row["blocked"] is True
    assert (await block(client, uid, False, reason="Cleared up")).json()["blocked"] is None
    r = await client.post(
        "/v1/orders", json={"quote_id": quote["id"], "channel": "web"}, headers={**auth("customer"), **idem()}
    )
    assert r.status_code == 201, r.text
    log = (await client.get("/v1/admin/audit?limit=20", headers=auth("ops"))).json()
    actions = [e["action"] for e in log if e["resource_id"] == uid]
    assert actions == ["customer.unblocked", "customer.blocked"]
    # The log goes back further than one page: any time can be asked for.
    first = next(e["occurred_at"] for e in log if e["action"] == "customer.blocked")

    async def about_them(**time: str) -> list[str]:
        r = await client.get("/v1/admin/audit", params=time, headers=auth("ops"))
        assert r.status_code == 200, r.text
        return [e["action"] for e in r.json() if e["resource_id"] == uid]

    assert await about_them(since=first) == actions and await about_them(until=first) == []


async def test_who_may_block(flow, client):
    uid = PRINCIPALS["customer"].uid
    assert (await block(client, uid, True)).status_code == 404  # never ordered, no profile
    await flow.order()
    assert (await block(client, uid, True, who="support")).status_code == 403
    assert (await block(client, uid, True, reason="  ")).status_code == 422


async def test_a_block_knows_a_new_guest_by_their_number(flow, client):
    """Whoever signs out is a new guest: another account, but the same number at the door."""
    await flow.order()
    assert (await block(client, PRINCIPALS["customer"].uid, True)).status_code == 200

    async def tries(url: str, quote: dict, **more):
        headers = {**auth("customer2"), **idem()}  # Bayo has no number on the account
        return await client.post(url, json={"quote_id": quote["id"], **more}, headers=headers)

    quote = await flow.quote("customer2")
    r = await tries("/v1/orders", quote, channel="web", contact_phone="0801 111 1111")
    assert (r.status_code, r.json()["error"]["code"]) == (403, "account_blocked"), r.text
    blocked = {"phone": "08011111111"}
    package = await parcel_quote(client, "customer2", pickup={**PICKUP, **blocked})
    assert (await tries("/v1/parcels", package)).status_code == 403
    interstate = await waybill_quote(client, who="customer2", sender={**SENDER, **blocked})
    assert (await tries("/v1/waybills", interstate)).status_code == 403
    # Somebody else's number is theirs, and a package may go to whom we have blocked.
    r = await tries("/v1/orders", quote, channel="web", contact_phone="0805 000 1111")
    assert r.status_code == 201, r.text
    package = await parcel_quote(
        client, "customer2", pickup={**PICKUP, "phone": "08050001111"}, dropoff={**DROPOFF_VI, **blocked}
    )
    assert (await tries("/v1/parcels", package)).status_code == 201


async def test_a_block_outlives_the_account_without_a_name(flow, client, container):
    uid = PRINCIPALS["customer"].uid
    await flow.order()
    await container.repos.orders.update(
        (await container.repos.orders.find())[0].id, {"status": "cancelled", "cancelled_at": None}
    )
    await client.get("/v1/me/profile", headers=auth("customer"))
    r = await block(client, uid, True, reason="Ada Obi, 0801 111 1111, five false claims")
    assert r.status_code == 200 and "marks" not in r.text
    r = await client.delete("/v1/me", headers=auth("customer"))
    assert r.status_code == 200, r.text

    kept = await container.repos.blocked_customers.get(uid)
    assert kept.reason == "(removed) (removed), (number hidden), five false claims"
    assert len(kept.marks) == 2 and not [m for m in kept.marks if "801" in m and "111" in m]
    # Our team finds it by the number or the address that somebody writes to us with, and nothing else about them.
    nobody = {"uid": uid, "name": None, "phone": None, "email": None, "since": None, "blocked": True}
    assert await look(client, "0801 111 1111") == [nobody]
    assert await look(client, "ADA@example.com") == [nobody]
    page = (await client.get(f"/v1/admin/customers/{uid}", headers=auth("support"))).json()
    assert page["blocked"]["reason"] == kept.reason and "marks" not in str(page)

    # The same person, back with a new account.
    quote = await flow.quote("customer2")
    body = {"quote_id": quote["id"], "channel": "web"}
    assert (
        await client.post("/v1/orders", json=body, headers={**auth("customer2"), **idem()})
    ).status_code == 403
    r = await block(client, uid, False, reason="It was somebody else")
    assert r.status_code == 200, r.text
    assert await look(client, "0801 111 1111") == []
    assert (
        await client.post("/v1/orders", json=body, headers={**auth("customer2"), **idem()})
    ).status_code == 201


async def test_lifting_the_block_of_an_account_that_is_gone(client, container):
    """Nothing is left of it but the block. Taking that away worked, so nobody is told "Customer not found"."""
    uid = PRINCIPALS["customer3"].uid
    await client.get("/v1/me/profile", headers=auth("customer3"))
    assert (await block(client, uid, True)).status_code == 200
    assert (await client.delete("/v1/me", headers=auth("customer3"))).status_code == 200
    r = await block(client, uid, False, reason="Cleared up")
    assert r.status_code == 200 and r.json()["blocked"] is None, r.text
    assert await container.repos.blocked_customers.get(uid) is None
    r = await client.get(f"/v1/admin/customers/{uid}", headers=auth("support"))
    assert r.status_code == 404


async def test_a_block_is_seen_and_lifted_on_the_new_account_too(flow, client, container):
    await flow.order()
    await block(client, PRINCIPALS["customer"].uid, True)
    new = PRINCIPALS["customer3"].uid
    await client.get("/v1/me/profile", headers=auth("customer3"))
    await container.repos.customers.update(new, {"phone": "+2348011111111"})
    assert {r["uid"]: r["blocked"] for r in await look(client, "08011111111")} == {
        PRINCIPALS["customer"].uid: True,
        new: True,
    }
    page = (await client.get(f"/v1/admin/customers/{new}", headers=auth("support"))).json()
    assert page["blocked"]["reason"] == "Three false claims", "our team sees why they cannot order"
    assert (await block(client, new, False, reason="Cleared up")).json()["blocked"] is None
    assert [r["blocked"] for r in await look(client, "08011111111")] == [False, False]


# ================================================================================================ the team
@pytest.fixture
def accounts(container):
    """What the sign-in service knows."""
    container.identity.users |= {
        "boss": {"uid": "boss", "name": "Bola", "email": "bola@example.com", "email_verified": True},
        "new": {"uid": "new", "name": "Chidi", "email": "chidi@example.com", "email_verified": True},
        "typed": {"uid": "typed", "email": "typed@example.com", "email_verified": False},
    }
    return container.identity


async def test_somebody_joins_the_team_and_leaves(client, container, accounts):
    await accounts.set_claims("new", ["customer", "rider"], {"r-jollof-junction": "staff"})
    found = await client.post(
        "/v1/admin/team/find", json={"email": "Chidi@example.com "}, headers=auth("admin")
    )
    assert (found.json()["uid"], found.json()["roles"]) == ("new", ["customer", "rider"])

    async def give(uid: str, *roles: str, who: str = "admin"):
        return await client.put(f"/v1/admin/team/{uid}", json={"roles": list(roles)}, headers=auth(who))

    r = await give("new", "support_agent")
    assert r.status_code == 200, r.text
    assert r.json()["roles"] == ["customer", "rider", "support_agent"]
    assert accounts.claims["new"] == {
        "roles": ["customer", "rider", "support_agent"],
        "restaurant_roles": {"r-jollof-junction": "staff"},
    }
    team = (await client.get("/v1/admin/team", headers=auth("admin"))).json()
    assert [(p["uid"], p["name"]) for p in team] == [("new", "Chidi")]

    assert (await give("new")).json()["roles"] == ["customer", "rider"]
    assert (await client.get("/v1/admin/team", headers=auth("admin"))).json() == []

    assert (await give("new", "rider")).status_code == 422  # not a role on the team
    assert (await give("nobody", "support_agent")).status_code == 404
    refused = await give("typed", "support_agent")
    assert refused.status_code == 422 and "not confirmed" in refused.text
    # Taking a role away always works, also from somebody who got theirs before addresses had to be confirmed.
    await accounts.set_claims("typed", ["support_agent", "super_admin"], {})
    assert (await give("typed", "support_agent", "finance_manager")).status_code == 422
    assert (await give("typed", "support_agent")).json()["roles"] == ["support_agent"]
    for who in ("ops", "support", "customer"):
        assert (await give("new", "support_agent", who=who)).status_code == 403, who
        assert (await client.get("/v1/admin/team", headers=auth(who))).status_code == 403, who
        r = await client.post("/v1/admin/team/find", json={"email": "a@b.co"}, headers=auth(who))
        assert r.status_code == 403, who


async def test_a_shops_people_each_with_a_login_of_their_own(client, container, accounts):
    ours, other = "r-jollof-junction", "r-mama-basira"
    owner = PRINCIPALS["owner"].uid
    accounts.users[owner] = {"uid": owner, "name": "Ola", "email": "ola@example.com", "email_verified": True}
    await accounts.set_claims(owner, ["customer", "restaurant_owner"], {ours: "owner"})
    await accounts.set_claims("new", ["customer", "rider", "support_agent"], {other: "manager"})

    async def people(who: str = "admin") -> list[tuple]:
        r = await client.get(f"/v1/admin/restaurants/{ours}/people", headers=auth(who))
        return [(p["name"], p["role"]) for p in r.json()] if r.is_success else r.status_code

    async def give(uid: str, role: str | None, who: str = "admin", shop: str = ours):
        url = f"/v1/admin/restaurants/{shop}/people/{uid}"
        return await client.put(url, json={"role": role}, headers=auth(who))

    assert await people() == [("Ola", "owner")]
    r = await give("new", "staff")
    assert r.json() == {
        "uid": "new",
        "name": "Chidi",
        "email": "chidi@example.com",
        "email_verified": True,
        "disabled": False,
        "role": "staff",
    }
    assert accounts.claims["new"] == {
        "roles": ["customer", "restaurant_manager", "restaurant_staff", "rider", "support_agent"],
        "restaurant_roles": {other: "manager", ours: "staff"},
    }, "what they are elsewhere stays"
    assert await people() == [("Chidi", "staff"), ("Ola", "owner")]
    await give("new", None)
    assert accounts.claims["new"] == {
        "roles": ["customer", "restaurant_manager", "rider", "support_agent"],
        "restaurant_roles": {other: "manager"},
    }
    assert await people() == [("Ola", "owner")]

    refused = await give("typed", "staff")
    assert refused.status_code == 422 and "not confirmed" in refused.text
    await accounts.set_claims("typed", ["restaurant_owner"], {ours: "owner"})
    assert (await give("typed", "staff")).json()["role"] == "staff"  # less than before always works
    assert (await give("typed", None)).is_success
    assert (await give("nobody", "staff")).status_code == 404
    assert (await give("new", "staff", shop="r-nowhere")).status_code == 404
    assert (await give("new", "cook")).status_code == 422
    for who in ("ops", "support", "owner", "customer"):
        assert ((await give("new", "owner", who=who)).status_code, await people(who)) == (403, 403), who


async def test_who_a_request_can_be_passed_on_to(client, accounts):
    async def give(uid: str, *roles: str) -> None:
        r = await client.put(f"/v1/admin/team/{uid}", json={"roles": list(roles)}, headers=auth("admin"))
        assert r.status_code == 200, r.text

    await give("new", "support_agent")
    await give("boss", "finance_manager")  # looks after money, not after requests
    r = await client.get("/v1/admin/support/people", headers=auth("support"))
    assert r.json() == [{"uid": "new", "name": "Chidi"}]
    for who in ("finance", "customer", "owner"):
        assert (await client.get("/v1/admin/support/people", headers=auth(who))).status_code == 403, who


async def test_an_administrator_from_the_script_is_on_the_list(client, container, accounts):
    uid = PRINCIPALS["admin"].uid
    accounts.users[uid] = {"uid": uid, "name": "First Admin", "email": "first@example.com"}
    await accounts.set_claims(uid, ["super_admin"], {})
    assert (await client.get("/v1/admin/team", headers=auth("admin"))).json() == []
    assert (await client.get("/v1/me", headers=auth("admin"))).status_code == 200  # the Command Centre opens
    [me] = (await client.get("/v1/admin/team", headers=auth("admin"))).json()
    assert me["name"] == "First Admin" and me["seen_at"]
    await client.get("/v1/me", headers=auth("customer"))
    assert await container.repos.get_user(PRINCIPALS["customer"].uid) is None


async def test_nobody_has_this_address(client, accounts):
    r = await client.post("/v1/admin/team/find", json={"email": "who@example.com"}, headers=auth("admin"))
    assert r.status_code == 404 and "yummy247.com" in r.text
    r = await client.post("/v1/admin/team/find", json={"email": "no address"}, headers=auth("admin"))
    assert r.status_code == 422


async def test_who_searched_for_customers_is_in_the_servers_log(flow, client, caplog):
    await client.patch("/v1/me/profile", json={"display_name": "Ada Obi"}, headers=auth("customer"))
    with caplog.at_level(logging.INFO, logger="gudmeal_api.services.people"):
        assert len(await look(client, "ada")) == 1
    [line] = [r for r in caplog.records if r.message == "customers searched"]
    assert line.extra_fields == {"staff_uid": PRINCIPALS["support"].uid, "found": 1}  # not what was typed


async def test_nobody_copies_the_list_of_customers(client):
    codes = [
        (
            await client.post("/v1/admin/customers/search", json={"q": f"a{n}"}, headers=auth("support"))
        ).status_code
        for n in range(35)
    ]
    assert set(codes[:30]) == {200} and codes[31:] == [429] * 4


async def test_who_opened_a_customers_page_is_in_the_servers_log(flow, client, caplog):
    await flow.order()
    uid = PRINCIPALS["customer"].uid
    with caplog.at_level(logging.INFO, logger="gudmeal_api.services.people"):
        await client.get(f"/v1/admin/customers/{uid}", headers=auth("support"))
    [line] = [r for r in caplog.records if r.message == "customer page opened"]
    assert line.extra_fields == {"staff_uid": PRINCIPALS["support"].uid, "customer_uid": uid}


async def test_who_asked_for_a_refund_does_not_agree_to_it(flow, client, container, accounts, monkeypatch):
    """Two people look at money that goes out, as long as there are two who may (ADR-0041)."""

    async def give(uid: str, *roles: str) -> None:
        r = await client.put(f"/v1/admin/team/{uid}", json={"roles": list(roles)}, headers=auth("admin"))
        assert r.status_code == 200, r.text

    async def asked(kobo: int) -> str:
        assert (await ask(client, order_id, who="admin", refund_amount_kobo=kobo)).status_code == 200
        return next(r.id for r in await refunds(container, order_id) if r.status == "requested")

    async def states() -> list[str]:
        return sorted(r.status for r in await refunds(container, order_id))

    order_id = (await flow.paid_order())["id"]
    await flow.deliver(order_id)
    await give("boss", "finance_manager")
    first = await asked(50_000)
    r = await decide(client, first, who="admin")
    assert r.status_code == 403 and r.json()["error"]["code"] == "own_request"
    assert await states() == ["requested"]
    assert (await decide(client, first, False, who="admin")).status_code == 200  # to take it back is no risk

    second = await asked(60_000)
    with monkeypatch.context() as m:

        async def down(_):
            raise RuntimeError("the sign-in service does not answer")

        m.setattr(accounts, "person", down)
        assert (await decide(client, second, who="admin")).status_code == 503  # not taken for "nobody else"
    assert await states() == ["rejected", "requested"]

    # Whoever cannot sign in any more, or looks after other things, is no second person.
    accounts.users["boss"]["disabled"] = True
    await give("new", "support_agent")
    assert (await decide(client, second, who="admin")).json()["status"] == "succeeded"
    log = (await client.get("/v1/admin/audit?limit=20", headers=auth("ops"))).json()
    [agreed] = [e for e in log if e["action"] == "refund.approved"]
    assert agreed["details"]["own_request"] is True and agreed["resource_id"] == second


async def test_somebody_else_agrees_to_a_refund(flow, client, container):
    order_id = (await flow.paid_order())["id"]
    await flow.deliver(order_id)
    assert (await ask(client, order_id, who="admin", refund_amount_kobo=50_000)).status_code == 200
    [row] = await refunds(container, order_id)
    assert (await decide(client, row.id, who="finance")).json()["status"] == "succeeded"
    log = (await client.get("/v1/admin/audit?limit=20", headers=auth("ops"))).json()
    [agreed] = [e for e in log if e["action"] == "refund.approved"]
    assert "own_request" not in agreed["details"]
