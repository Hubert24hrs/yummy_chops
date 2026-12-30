"""A rider's emergency reaches the team with who, where and when (audit of 24 December 2026).

The alert used to carry a position with no time (the phone could send one from hours before), it had no phone number
or order with it, nobody was told, and the Support page did not show it at first.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from conftest import PRINCIPALS, Flow, auth

ALERT = "/v1/rider/emergency"
SPOT = {"lat": 6.4478, "lng": 3.4723}


async def _open(client: httpx.AsyncClient, who: str = "support") -> list[dict]:
    r = await client.get("/v1/admin/emergencies", headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def test_the_team_sees_who_where_when_and_which_order(flow: Flow, client: httpx.AsyncClient, container):
    order = await flow.paid_order()
    await container.repos.riders.update(
        "demo-rider-1", {"active_order_ids": [order["id"]], "phone": "+2348099999999"}
    )
    body = {"description": "A car hit my bike", **SPOT, "location_age_seconds": 40}
    r = await client.post(ALERT, json=body, headers=auth("rider1"))
    assert r.status_code == 201, r.text
    assert set(r.json()) >= {"id", "status"}
    assert "assigned_to" not in r.json()
    # In the rider's own list it is what they wrote, without our mark.
    assert (r.json()["category_label"], r.json()["description"]) == ("Emergency", "A car hit my bike")

    for who in ("support", "ops", "admin"):
        [alert] = await _open(client, who)
        assert alert["rider"] == {
            "uid": "demo-rider-1",
            "name": "Chidi Okafor",
            "phone": "+2348099999999",
            "vehicle": "motorcycle",
        }
        assert alert["location"] == SPOT
        assert 35 <= alert["location_age_seconds"] <= 60
        assert alert["order_id"] == order["id"]
        assert "A car hit my bike" in alert["description"]
        assert (alert["status"], alert["assigned_to"], alert["assigned_name"]) == ("escalated", None, None)
    # One of us takes it: the others read who, or "Our team" when the sign-in has no name.
    path = f"/v1/admin/support/tickets/{alert['id']}"
    for name, shown in ((None, "Our team"), ("Emeka", "Emeka")):
        container.verifier._fallback.principals["support"] = replace(PRINCIPALS["support"], name=name)
        r = await client.patch(path, json={"assigned_to": "me"}, headers=auth("support"))
        assert r.status_code == 200, r.text
        assert (await _open(client, "ops"))[0]["assigned_name"] == shown
    # And gives it to somebody else.
    container.identity.users["ops-1"] = {"uid": "ops-1", "name": "Ngozi"}
    container.identity.claims["ops-1"] = {"roles": ["operations_manager"]}
    r = await client.patch(path, json={"assigned_to": "ops-1"}, headers=auth("support"))
    assert r.status_code == 200, r.text
    assert "[" not in r.json()["description"]
    [alert] = await _open(client)
    assert (alert["assigned_to"], alert["assigned_name"]) == ("ops-1", "Ngozi")
    for who in ("finance", "customer", "rider2", "owner"):
        assert (await client.get("/v1/admin/emergencies", headers=auth(who))).status_code == 403


async def test_without_a_position_from_the_phone_the_last_known_one_goes_with_its_age(client, container):
    seen = datetime.now(UTC) - timedelta(hours=3)
    await container.repos.riders.update("demo-rider-1", {"last_location": SPOT, "last_location_at": seen})
    r = await client.post(ALERT, json={"description": "Help me"}, headers=auth("rider1"))
    assert r.status_code == 201, r.text
    [alert] = await _open(client)
    assert alert["location"] == SPOT
    assert (
        3 * 3600 - 5 <= alert["location_age_seconds"] <= 3 * 3600 + 60
    )  # shown as three hours old, not as now


async def test_a_position_without_an_age_is_not_passed_off_as_new(client):
    """The apps already on phones send no age."""
    await client.post(ALERT, json={"description": "Help me", **SPOT}, headers=auth("rider1"))
    [alert] = await _open(client)
    assert alert["location"] == SPOT and alert["location_age_seconds"] is None


async def test_the_position_can_follow_the_alert(client):
    sent = (await client.post(ALERT, json={"description": "Robbery"}, headers=auth("rider1"))).json()
    path = f"{ALERT}/{sent['id']}/location"
    assert (await client.put(path, json=SPOT, headers=auth("rider2"))).status_code == 404
    assert (await client.put(path, json=SPOT, headers=auth("rider1"))).status_code == 204
    [alert] = await _open(client)
    assert alert["location"] == SPOT and alert["location_age_seconds"] <= 5


async def test_an_alert_stays_on_screen_until_it_is_dealt_with(client):
    sent = (
        await client.post(ALERT, json={"description": "Fell off the bike"}, headers=auth("rider1"))
    ).json()
    ticket = f"/v1/admin/support/tickets/{sent['id']}"
    on_it = {"status": "in_progress", "resolution": "We are calling you now."}
    assert (await client.patch(ticket, json=on_it, headers=auth("support"))).status_code == 200
    [alert] = await _open(client)
    assert alert["status"] == "in_progress"
    done = {"status": "resolved", "resolution": "You are safe and a doctor has seen you."}
    assert (await client.patch(ticket, json=done, headers=auth("support"))).status_code == 200
    assert await _open(client) == []


async def test_what_needs_an_answer_is_one_list(client):
    """The Support page opened on "open" tickets, which left out everything escalated: every rider emergency."""
    ticket = {"category": "other", "description": "Where is my receipt?", "channel": "app"}
    await client.post("/v1/support/tickets", json=ticket, headers=auth("customer"))
    await client.post(ALERT, json={"description": "Help me"}, headers=auth("rider1"))
    r = await client.get("/v1/admin/support/tickets?status=active", headers=auth("support"))
    assert [t["priority"] for t in r.json()] == ["urgent", "normal"]


async def test_an_alert_is_logged_loudly_and_never_blocked_by_other_tickets(
    client, caplog: pytest.LogCaptureFixture
):
    caplog.set_level(logging.INFO, logger="gudmeal_api")
    ticket = {"category": "other", "description": "A question", "channel": "app"}
    for _ in range(12):  # uses up the allowance for tickets
        await client.post("/v1/support/tickets", json=ticket, headers=auth("rider1"))
    r = await client.post(ALERT, json={"description": "Help me", **SPOT}, headers=auth("rider1"))
    assert r.status_code == 201, r.text
    loud = [r for r in caplog.records if r.levelno == logging.CRITICAL]
    assert [r.getMessage() for r in loud] == ["rider emergency"]
    fields = loud[0].extra_fields
    assert fields["rider_id"] == "demo-rider-1"
    assert "lat" not in fields and "Help me" not in str(fields)  # no position or words of theirs in the logs
