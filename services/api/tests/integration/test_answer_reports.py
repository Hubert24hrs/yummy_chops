"""Customers can report something Yummy, the AI assistant, wrote (audit of 25 December 2026).

Google Play asks this of every app with AI answers: a way to report an offensive one without leaving the app. There was
none; a customer had to find the Support page and describe the answer from memory."""

from __future__ import annotations

from conftest import auth

REPORTS = "/v1/support/answer-reports"


async def test_a_reported_answer_reaches_the_team_with_the_question(client, container):
    r = await client.post(
        REPORTS,
        json={
            "reason": "offensive",
            "answer": "Something rude.",
            "question": "What can I eat?",
            "channel": "app",
        },
        headers=auth("customer"),
    )
    assert r.status_code == 201, r.text
    mine = (await client.get("/v1/support/tickets", headers=auth("customer"))).json()
    assert [t["id"] for t in mine] == [r.json()["id"]] and mine[0]["category"] == "ai_answer"

    [ticket] = (await client.get("/v1/admin/support/tickets?status=active", headers=auth("support"))).json()
    assert ticket["priority"] == "high" and ticket["channel"] == "app"
    for part in ("offensive or unsafe", "Something rude.", "What can I eat?"):
        assert part in ticket["description"], ticket["description"]
    # The team answers it like any other ticket, and the customer is told.
    r = await client.patch(
        f"/v1/admin/support/tickets/{ticket['id']}",
        json={"status": "resolved", "resolution": "Thank you. We changed how Yummy answers this."},
        headers=auth("support"),
    )
    assert r.status_code == 200, r.text
    [mine] = (await client.get("/v1/support/tickets", headers=auth("customer"))).json()
    assert mine["resolution"].startswith("Thank you")


async def test_a_wrong_answer_waits_its_turn_and_a_long_one_is_shortened(client):
    r = await client.post(
        REPORTS,
        json={"reason": "wrong", "answer": "ab " * 2000, "question": "why " * 1000, "channel": "web"},
        headers=auth("customer"),
    )
    assert r.status_code == 201, r.text
    [ticket] = (await client.get("/v1/admin/support/tickets?status=active", headers=auth("support"))).json()
    assert ticket["priority"] == "normal" and ticket["channel"] == "web"
    assert len(ticket["description"]) <= 2000 and "…" in ticket["description"]
    assert "ab ab" in ticket["description"] and "why why" in ticket["description"]


async def test_a_report_needs_an_answer_a_known_reason_and_someone_signed_in(client):
    good = {"reason": "other", "answer": "Hello", "channel": "app"}
    assert (await client.post(REPORTS, json=good)).status_code == 401
    for bad in ({"answer": "  "}, {"answer": ""}, {"reason": "boring"}, {"channel": "whatsapp"}):
        r = await client.post(REPORTS, json={**good, **bad}, headers=auth("customer"))
        assert r.status_code == 422, (bad, r.text)
    # The question is optional: Yummy can also speak first.
    assert (await client.post(REPORTS, json=good, headers=auth("customer"))).status_code == 201
