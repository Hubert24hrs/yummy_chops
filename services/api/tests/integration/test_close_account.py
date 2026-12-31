"""Riders and shops ask for their account to be closed (audit of 24 December 2026).

Google Play wants a way to ask for it inside every app people can sign up in. Customers delete their account
themselves; riders and shops were only told to write an email, and the rider app did not even say that."""

from __future__ import annotations

from conftest import auth


async def test_a_rider_asks_from_the_app_and_the_team_gets_what_it_needs(client, container):
    r = await client.post("/v1/me/closure-request", headers=auth("rider1"))
    assert r.status_code == 201, r.text
    asked = r.json()
    assert asked["status"] == "open"
    # In their own list it reads as what they asked for, not as our note about them.
    assert (asked["category_label"], asked["description"]) == (
        "Closing my account",
        "Please close my account.",
    )
    # Pressing it again does not make a second one.
    again = await client.post("/v1/me/closure-request", headers=auth("rider1"))
    assert again.json()["id"] == asked["id"]

    tickets = (await client.get("/v1/admin/support/tickets?status=active", headers=auth("support"))).json()
    [ticket] = [t for t in tickets if t["category"] == "account"]
    assert ticket["opened_by"] == "demo-rider-1" and ticket["priority"] == "high"
    # Who it is and how to reach them, without looking anything up.
    for part in ("Chidi Okafor", "+234", "rider"):
        assert part in ticket["description"], ticket["description"]
    assert "[" not in ticket["description"], "our mark is for the server"
    # Dealt with: asking later starts afresh.
    r = await client.patch(
        f"/v1/admin/support/tickets/{ticket['id']}",
        json={"status": "resolved", "resolution": "Closed as you asked."},
        headers=auth("support"),
    )
    assert r.status_code == 200, r.text
    assert (await client.post("/v1/me/closure-request", headers=auth("rider1"))).json()["id"] != asked["id"]


async def test_a_shop_owner_can_ask_too_and_a_visitor_cannot(client):
    r = await client.post("/v1/me/closure-request", headers=auth("owner"))
    assert r.status_code == 201, r.text
    asked = await client.get(f"/v1/admin/support/tickets/{r.json()['id']}", headers=auth("support"))
    assert "their shop account" in asked.json()["description"]
    assert (await client.post("/v1/me/closure-request")).status_code == 401
