"""The Command Centre's customers and the team (services/people.py)."""

from __future__ import annotations

import logging

import pytest
from test_money_fixes import refunds
from test_refund_journeys import ask, decide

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
    assert [t["reference"] for t in page["tickets"]] == [r.json()["reference"]]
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


async def test_who_may_block(flow, client):
    uid = PRINCIPALS["customer"].uid
    assert (await block(client, uid, True)).status_code == 404  # never ordered, no profile
    await flow.order()
    assert (await block(client, uid, True, who="support")).status_code == 403
    assert (await block(client, uid, True, reason="  ")).status_code == 422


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
    for who in ("ops", "support", "customer"):
        assert (await give("new", "support_agent", who=who)).status_code == 403, who
        assert (await client.get("/v1/admin/team", headers=auth(who))).status_code == 403, who
        r = await client.post("/v1/admin/team/find", json={"email": "a@b.co"}, headers=auth(who))
        assert r.status_code == 403, who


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
