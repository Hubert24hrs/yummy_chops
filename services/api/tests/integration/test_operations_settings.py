"""The limits for running orders, as the team changes them in the Command Centre (ADR-0040)."""

from sqlalchemy import select

from conftest import auth
from gudmeal_api.ledger.tables import AuditEvent

URL = "/v1/admin/config/operations"


async def test_open_limits_show_the_servers_own_values(client, container):
    r = await client.get(URL, headers=auth("ops"))
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["version"] == 1 and doc["shops"]["accept_seconds"] is None
    assert doc["defaults"]["shops"]["accept_seconds"] == container.settings.restaurant_accept_timeout_seconds
    assert doc["defaults"]["riders"]["call_lead_minutes"] == container.settings.dispatch_call_lead_minutes
    assert "version" not in doc["defaults"]


async def test_new_limits_count_at_once_and_are_written_down(client, container):
    doc = (await client.get(URL, headers=auth("admin"))).json()
    doc["shops"]["accept_seconds"] = 300
    doc["riders"]["no_rider_minutes"] = 7
    r = await client.put(URL, json=doc, headers=auth("admin"))
    assert r.status_code == 200, r.text
    assert (r.json()["version"], r.json()["shops"]["accept_seconds"]) == (2, 300)
    used = await container.limits.get()
    assert (used.shops.accept_seconds, used.riders.no_rider_minutes) == (300, 7)
    async with container.db.session() as s:
        rows = (await s.execute(select(AuditEvent))).scalars().all()
    row = next(x for x in rows if x.action == "config.operations_published")
    assert row.actor_id == "admin-1" and row.details["config"]["shops"]["accept_seconds"] == 300
    # The one that was left open counted as the server's own.
    assert row.details["changes"] == [
        {"field": "shops.accept_seconds", "before": doc["defaults"]["shops"]["accept_seconds"], "after": 300},
        {
            "field": "riders.no_rider_minutes",
            "before": doc["defaults"]["riders"]["no_rider_minutes"],
            "after": 7,
        },
    ]


async def test_nobody_undoes_a_colleagues_change(client):
    doc = (await client.get(URL, headers=auth("admin"))).json()
    assert (await client.put(URL, json=doc, headers=auth("admin"))).status_code == 200
    late = await client.put(URL, json=doc, headers=auth("admin"))
    assert late.status_code == 409 and late.json()["error"]["code"] == "version_conflict"
    assert late.json()["error"]["message"] == "Someone else changed these settings. Load them again."


async def test_only_those_who_may_can_read_or_change_them(client):
    doc = (await client.get(URL, headers=auth("admin"))).json()
    for who in ("customer", "owner", "rider1", "support"):
        assert (await client.get(URL, headers=auth(who))).status_code == 403, who
    for who in ("ops", "finance", "support", "customer"):
        assert (await client.put(URL, json=doc, headers=auth(who))).status_code == 403, who


async def test_a_limit_that_makes_no_sense_is_refused(client):
    doc = (await client.get(URL, headers=auth("admin"))).json()
    doc["shops"]["accept_seconds"] = 5  # nobody can answer in five seconds
    assert (await client.put(URL, json=doc, headers=auth("admin"))).status_code == 422
    doc["shops"]["accept_seconds"] = None
    # The refund policy, the help pages and the app say 48 hours: less would refuse people who go by them.
    for hours, answer in ((24, 422), (48, 200)):
        doc["cancellations"]["dispute_hours"] = hours
        assert (await client.put(URL, json=doc, headers=auth("admin"))).status_code == answer, hours
