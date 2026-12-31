"""Tickets from the first word to the rating (ADR-0042): what whoever asked, our team and the shop see of them, the photos,
passing on, opening again, the targets, and what a ticket has to do with a refund."""

from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime, timedelta

import pytest

from conftest import PRINCIPALS, auth
from gudmeal_api.services.support import COUNTS_AS_DONE, MONEY_ASKED_FOR, PHOTOS

DESK = "/v1/admin/support/tickets"
MINE = "/v1/support/tickets"
SHOP = "/v1/partner/restaurants/r-jollof-junction/complaints"
PNG = b"\x89PNG\r\n\x1a\n" + b"a photo of the bag"


def data_url(raw: bytes = PNG) -> dict[str, str]:
    return {"data": f"data:image/png;base64,{base64.b64encode(raw).decode()}"}


async def ask(client, who: str = "customer", **ticket) -> dict:
    body = {"category": "missing_item", "description": "The plantain was not in the bag", **ticket}
    r = await client.post(MINE, json=body, headers=auth(who))
    assert r.status_code == 201, r.text
    return r.json()


async def do(client, ticket: dict, step: str, who: str = "customer", **body):
    return await client.post(f"{MINE}/{ticket['id']}/{step}", json=body, headers=auth(who))


async def answer(client, ticket: dict, who: str = "support", **body) -> dict:
    r = await client.patch(f"{DESK}/{ticket['id']}", json=body, headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def seen(client, ticket: dict, who: str = "customer") -> dict:
    url = f"{DESK}/{ticket['id']}" if who in ("support", "ops") else f"{MINE}/{ticket['id']}"
    r = await client.get(url, headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def desk(client, who: str = "support", **params) -> list[str]:
    r = await client.get(DESK, params=params, headers=auth(who))
    assert r.status_code == 200, r.text
    return [t["id"] for t in r.json()]


async def later(container, ticket: dict, **by: float) -> None:
    """Time passes for this ticket."""
    back = timedelta(**by)
    doc = await container.repos.tickets.get(ticket["id"])
    moved = {k: v - back for k, v in doc.model_dump().items() if isinstance(v, datetime)}
    await container.repos.tickets.update(ticket["id"], moved)


# ------------------------------------------------------------------------------------------- a complaint about an order
async def test_a_complaint_names_the_things_and_reaches_the_shop(flow, client, container):
    order = await flow.paid_order(lines=[{"item_id": "r-jollof-junction-drink-0", "quantity": 3}])
    ticket = await ask(
        client,
        order_id=order["id"],
        lines=[{"line": 0, "quantity": 9}],
        description="Two were missing. Call me on 0803 123 4567 or write to ada@example.com",
    )
    [line] = ticket["lines"]
    name = (await flow.doc(order["id"])).lines[0].name
    assert line == {"line": 0, "name": name, "quantity": 3}, "never more than was ordered, by our own name"
    assert ticket["reference"].startswith("HELP-") and len(ticket["reference"]) == 11
    assert ticket["order_code"] == order["short_code"]
    assert ticket["category_label"] == "Something is missing"
    assert ticket["status_label"] == "Waiting for our team"
    assert ticket["answer_text"] == "We aim to answer within 24 hours."
    assert ticket["can"] == {"reply": True, "photo": True, "escalate": False, "reopen": False, "rate": False}
    # They have it in writing, with its number, also when they asked in a chat or closed the page.
    [note] = [n for n in container.notifier.sent if n.title == "We have your request"]
    assert note.recipient_uid == PRINCIPALS["customer"].uid and note.data["ticket_id"] == ticket["id"]
    assert note.body == (
        f"Something is missing, number {ticket['reference']}. We aim to answer within 24 hours."
    )
    assert not {"priority", "notes", "shop_response", "assigned_to", "opened_by"} & set(ticket)

    # The shop hears of it, and reads what was wrong without who the customer is.
    assert flow.told("owner")[-1] == "A customer reported a problem"
    [complaint] = (await client.get(SHOP, headers=auth("kitchen"))).json()
    assert complaint["text"] == "Two were missing. Call me on (number hidden) or write to (email hidden)"
    assert complaint["lines"] == ticket["lines"] and complaint["can_reply"]
    assert not {"opened_by", "opened_by_name", "photos", "messages", "priority"} & set(complaint)
    r = await client.post(
        f"{SHOP}/{ticket['id']}/reply", json={"text": "We packed three."}, headers=auth("kitchen")
    )
    assert r.status_code == 200 and r.json()["shop_response"]["text"] == "We packed three."
    assert "We packed three." not in str(await seen(client, ticket)), "only our team reads that"
    assert (await seen(client, ticket, "support"))["shop_response"]["text"] == "We packed three."
    # Another shop sees nothing of it, and cannot answer it either.
    other = "/v1/partner/restaurants/g-freshbasket/complaints"
    assert (await client.get(other, headers=auth("kitchen"))).status_code == 403
    await answer(client, ticket, status="resolved", resolution="Sorry! Your refund is on its way.")
    r = await client.post(
        f"{SHOP}/{ticket['id']}/reply", json={"text": "One more thing"}, headers=auth("kitchen")
    )
    assert r.status_code == 409, "our team has decided"


async def test_only_complaints_about_the_shop_reach_it(flow, client):
    order = await flow.paid_order()
    before = len(flow.told("owner"))
    for category in ("rider", "payment", "late_delivery", "other"):
        await ask(client, category=category, order_id=order["id"], description=f"About the {category}")
    assert (await client.get(SHOP, headers=auth("kitchen"))).json() == []
    assert len(flow.told("owner")) == before


async def test_a_ticket_sent_twice_is_one(flow, client, container):
    order = await flow.paid_order()
    first = await ask(client, order_id=order["id"])
    assert (await ask(client, order_id=order["id"]))["id"] == first["id"], "a poor connection sent it again"
    assert (await ask(client, order_id=order["id"], description="The drink too"))["id"] != first["id"]
    for line in (0, 1):  # the same words about another dish are another problem
        await ask(client, order_id=order["id"], lines=[{"line": line, "quantity": 1}])
    mine = (await client.get(MINE, headers=auth("customer"))).json()
    assert [[ln["line"] for ln in t["lines"]] for t in mine] == [[1], [0], [], []]
    # Once it was answered and closed, the same words are a new problem, also within these minutes.
    await answer(client, first, status="resolved", resolution="We sent it")
    again = await ask(client, order_id=order["id"])
    assert again["id"] != first["id"] and again["status"] == "open"
    await later(container, again, minutes=11)
    assert (await ask(client, order_id=order["id"]))["id"] not in (first["id"], again["id"])


async def test_a_double_tap_makes_one_request(flow, client, container, monkeypatch):
    """Both arrive at the same moment, on two servers."""
    order = await flow.paid_order()
    before = len(flow.told("owner"))
    body = {"category": "quality", "description": "The rice was sour", "order_id": order["id"]}
    a, b = await asyncio.gather(*(client.post(MINE, json=body, headers=auth("customer")) for _ in range(2)))
    assert (a.status_code, b.status_code) == (201, 201) and a.json()["id"] == b.json()["id"]
    assert flow.told("owner")[before:] == ["A customer reported a problem"]
    assert len((await client.get(SHOP, headers=auth("kitchen"))).json()) == 1


async def test_nobody_complains_in_the_customers_name(flow, client):
    """It would count against the rider or the shop."""
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    body = {"category": "quality", "description": "The rice was sour", "order_id": order["id"]}
    for who in ("kitchen", rider, "support"):
        r = await client.post(MINE, json={**body, "role": "customer"}, headers=auth(who))
        assert r.status_code == 403, who
    assert (await client.get(SHOP, headers=auth("kitchen"))).json() == []
    ours = await ask(client, "support", order_id=order["id"])  # somebody of our team, about any order
    assert (await seen(client, ours, "support"))["opened_by_role"] == "team"


async def test_an_answer_goes_to_where_it_was_asked(client):
    """The owner of a shop orders food too, and may ride."""
    asked = {
        "customer": await ask(client, "owner", category="account", description="Change my name"),
        "shop": await ask(
            client,
            "owner",
            category="payment",
            description="My payout is late",
            role="shop",
            restaurant_id="r-jollof-junction",
        ),
        "rider": await ask(client, "rider1", category="payment", description="My pay is short", role="rider"),
    }
    for role, ticket in asked.items():
        await answer(client, ticket, resolution="Done")
        who = "rider1" if role == "rider" else "owner"
        for app in ("customer", "shop", "rider"):
            url = "/v1/me/notifications"
            listed = (await client.get(url, params={"app": app}, headers=auth(who))).json()
            got = [n for n in listed if n["data"].get("ticket_id") == ticket["id"]]
            assert bool(got) == (app == role), (role, app)
            assert all(n["data"]["role"] == role for n in got)
        dot = await client.get("/v1/me/notifications/unread", params={"app": role}, headers=auth(who))
        assert dot.json() == {"unread": 2}, role  # that it arrived, and the answer


async def test_alerts_about_money_are_not_for_the_help_desk(client, container):
    now, text = datetime.now(UTC), "₦9,350 was to be paid, and the payment PAY-REF-1 is not that."
    alert = "watch-payment_check-p1"
    await container.watch._raise(alert, "payment_check", "A payment does not fit", text, since=now, now=now)
    assert await desk(client, category="operations") == []
    assert (await client.get(f"{DESK}/{alert}", headers=auth("support"))).status_code == 403
    assert await desk(client, "admin", category="operations") == [alert]
    assert (await client.get(f"{DESK}/{alert}", headers=auth("admin"))).json()["description"] == text


async def test_chosen_things_say_enough(flow, client):
    order = await flow.paid_order()
    ticket = await ask(client, order_id=order["id"], description="", lines=[{"line": 0, "quantity": 1}])
    assert ticket["description"].startswith("Something is missing: 1 × ")
    r = await client.post(MINE, json={"category": "other", "description": " hm "}, headers=auth("customer"))
    assert r.status_code == 422
    r = await client.post(
        MINE,
        json={"category": "quality", "order_id": order["id"], "lines": [{"line": 7, "quantity": 1}]},
        headers=auth("customer"),
    )
    assert r.status_code == 422 and r.json()["error"]["details"]["field"] == "lines"


async def test_older_apps_still_name_what_is_missing(flow, client):
    order = await flow.paid_order()
    item = (await flow.doc(order["id"])).lines[0]
    ticket = await ask(client, order_id=order["id"], missing_item_ids=[item.item_id])
    assert ticket["lines"] == [{"line": 0, "name": item.name, "quantity": item.quantity}]


# ------------------------------------------------------------------------------------------- back and forth
async def test_writing_back_and_forth_keeps_every_word(flow, client, container):
    ticket = await ask(client, category="other", description="Can I change my phone number?")
    team = await answer(client, ticket, resolution="Yes. Which number should it be?")
    assert team["status"] == "in_progress" and team["assigned_to"] == PRINCIPALS["support"].uid
    assert team["first_answer_at"] and team["waiting_since"] is None and not team["overdue"]
    assert flow.told("customer")[-1] == "We're looking into your request"
    theirs = await seen(client, ticket)
    assert theirs["answer_text"] is None, "we answered"
    assert theirs["messages"][-1]["text"] == "Yes. Which number should it be?"
    assert "by_name" not in theirs["messages"][-1] and team["messages"][-1]["by_name"]

    r = await do(client, ticket, "reply", text="0803 000 0000, please")
    assert r.status_code == 200 and r.json()["answer_text"] == "We aim to answer within 24 hours."
    assert (await seen(client, ticket, "support"))["waiting_since"]
    # A change without words erases nothing, and what we write for each other stays among us.
    news = len(flow.told("customer"))
    team = await answer(client, ticket, note="Checked their ID", priority="high")
    assert team["resolution"] == "Yes. Which number should it be?" and team["priority"] == "high"
    assert [n["text"] for n in team["notes"]] == ["Checked their ID"]
    assert len(flow.told("customer")) == news
    assert "Checked their ID" not in str(await seen(client, ticket))

    await answer(client, ticket, status="resolved", resolution="Done!")
    await answer(client, ticket, status="resolved", resolution="Done!")  # pressed twice
    theirs = await seen(client, ticket)
    assert [(m["from"], m["text"]) for m in theirs["messages"]] == [
        ("team", "Yes. Which number should it be?"),
        ("customer", "0803 000 0000, please"),
        ("team", "Done!"),
    ]
    assert theirs["status"] == "resolved" and theirs["resolved_at"]
    assert flow.told("customer")[-1] == "Your request is solved" and len(flow.told("customer")) == news + 1
    r = await do(client, ticket, "reply", text="Thanks")
    assert r.status_code == 409


async def test_nobody_else_gets_into_a_ticket(flow, client):
    ticket = await ask(client, category="payment", description="I was charged twice")
    for who in ("customer2", "owner", "rider1"):
        assert (await client.get(f"{MINE}/{ticket['id']}", headers=auth(who))).status_code == 404
        assert (await do(client, ticket, "reply", who, text="Hello")).status_code == 404
        assert (await do(client, ticket, "rating", who, stars=1)).status_code == 404
        assert (await client.get(f"{DESK}/{ticket['id']}", headers=auth(who))).status_code == 403
    # Not even our team writes in the name of whoever asked.
    assert (await do(client, ticket, "reply", "support", text="Hello")).status_code == 404


# ------------------------------------------------------------------------------------------- photos
async def test_photos_are_for_whoever_sent_them_and_our_team(flow, client, container):
    ticket = await ask(client, category="damaged", description="The soup came open")
    r = await do(client, ticket, "photos", **data_url())
    assert r.status_code == 201 and r.json()["photos"] == 1
    assert (await do(client, ticket, "photos", **data_url())).json()["photos"] == 1, "the same one again"
    url = f"{MINE}/{ticket['id']}/photos/0"
    for who in ("customer", "support"):
        r = await client.get(url, headers=auth(who))
        assert r.status_code == 200 and r.content == PNG and r.headers["content-type"] == "image/png"
        assert "no-store" in r.headers["cache-control"]
    for who in ("customer2", "owner", "finance"):
        assert (await client.get(url, headers=auth(who))).status_code == 404
    assert (await client.get(f"{MINE}/{ticket['id']}/photos/1", headers=auth("customer"))).status_code == 404

    r = await do(client, ticket, "photos", data=base64.b64encode(b"%PDF-1.7 not a photo").decode())
    assert r.status_code == 422 and "PDF" not in r.json()["error"]["message"]
    for n in range(3):
        r = await do(client, ticket, "photos", **data_url(PNG + bytes([n])))
    assert r.json()["photos"] == 4 and r.json()["can"]["photo"] is False
    kept = len(container.support.files.files)
    r = await do(client, ticket, "photos", **data_url(PNG + b"five"))
    assert r.status_code == 409 and len(container.support.files.files) == kept
    assert {"image/jpeg", "image/png", "image/webp"} == PHOTOS


async def test_a_deleted_account_leaves_nothing_they_wrote_and_no_name(flow, client, container):
    """An address or a name can stand in any sentence of theirs. What we answered loses the ones we know."""
    ticket = await ask(client, category="other", description="I live at 9 Bourdillon Road, ask for Ada")
    await do(client, ticket, "photos", **data_url())
    await answer(client, ticket, resolution="Hello Ada, we ring you on 0803 123 4567")
    await do(client, ticket, "messages", text="Ring the bell of flat 3")
    await do(client, ticket, "escalate", reason="Nobody rang at Bourdillon Road")
    await answer(client, ticket, status="resolved", resolution="Solved")
    r = await do(client, ticket, "rating", stars=1, comment="Ask my neighbour at number 7")
    assert r.status_code == 200, r.text
    r = await client.delete("/v1/me", headers=auth("customer"))
    assert r.status_code == 200, r.text
    left = await seen(client, ticket, "support")
    text = str(left)
    assert not [w for w in ("Bourdillon", "Ada", "0803", "flat 3", "neighbour") if w in text], text
    assert "Hello (removed), we ring you on (number hidden)" in text and "Solved" in text
    assert left["rating"] == 1 and left["photos"] == 0 and left["opened_by_name"] is None
    assert not [p for p in container.support.files.files if ticket["id"] in p]


async def test_a_photo_that_could_not_be_saved_does_not_stay(client, container, monkeypatch):
    ticket = await ask(client, category="other", description="Look at this")

    async def no_answer(*args):
        raise RuntimeError("the database did not answer")

    monkeypatch.setattr(container.support, "_change", no_answer)
    with pytest.raises(RuntimeError):
        await do(client, ticket, "photos", **data_url())
    assert not container.support.files.files


# ------------------------------------------------------------------------------------------- in time
async def test_passing_on_when_the_answer_does_not_help_or_does_not_come(flow, client, container):
    ticket = await ask(client, category="payment", description="Where is my refund?")
    r = await do(client, ticket, "escalate", reason="Hurry")
    assert r.status_code == 409 and "still has time" in r.json()["error"]["message"]

    await answer(client, ticket, resolution="It is on its way")
    r = await do(client, ticket, "escalate", reason="You said that last week")
    assert r.status_code == 200, r.text
    assert r.json()["status_label"] == "Passed on to a senior member of our team"
    assert r.json()["can"]["escalate"] is False
    team = await seen(client, ticket, "support")
    assert team["priority"] == "urgent" and team["assigned_to"] is None
    assert team["escalation_reason"] == "You said that last week"
    assert (await do(client, ticket, "escalate")).status_code == 409, "once"
    # Solved, and open again: why it went up then is no news now.
    await answer(client, ticket, status="resolved", resolution="It arrived today")
    assert (await do(client, ticket, "reopen", text="It did not")).status_code == 200
    assert (await seen(client, ticket, "support"))["escalation_reason"] is None

    slow = await ask(client, category="rider", description="The rider was rude to me")
    await later(container, slow, hours=3)  # we want to answer this kind within two hours
    waiting = await seen(client, slow)
    assert waiting["can"]["escalate"] and "takes longer than it should" in waiting["answer_text"]
    assert (await do(client, slow, "escalate")).status_code == 200


async def test_a_late_ticket_goes_up_by_itself_once(flow, client, container):
    ticket = await ask(client, category="other", description="A question about my address")
    await answer(client, ticket, assigned_to="me")
    news = len(flow.told("customer"))
    assert (await flow.sweep())["tickets_passed_on"] == 0
    await later(container, ticket, hours=25)
    assert await desk(client, overdue=True) == [ticket["id"]]
    overview = (await client.get("/v1/admin/overview", headers=auth("ops"))).json()
    assert (overview["open_tickets"], overview["overdue_tickets"]) == (1, 1)

    assert "requests_waiting" not in await flow.alerts()
    assert (await flow.sweep())["tickets_passed_on"] == 1
    team = await seen(client, ticket, "support")
    assert (team["status"], team["priority"], team["assigned_to"]) == ("escalated", "high", None)
    alert = (await flow.alerts())["requests_waiting"]  # and somebody senior hears of it
    assert alert["priority"] == "high" and ticket["reference"] in alert["text"]
    assert team["notes"][-1]["text"].startswith("Not answered in time. It was with ")
    assert len(flow.told("customer")) == news, "nobody of us has looked at it yet"
    assert (await flow.sweep())["tickets_passed_on"] == 0
    trail = (
        await client.get("/v1/admin/audit", params={"resource_id": ticket["id"]}, headers=auth("ops"))
    ).json()
    assert ("system", "ticket.passed_on") in [(row["actor_id"], row["action"]) for row in trail]
    await answer(client, ticket, status="resolved", resolution="You can change it under Account")
    await flow.sweep()
    assert "requests_waiting" not in await flow.alerts()


async def test_one_alert_for_all_requests_that_went_up(flow, client, container):
    first, second = [
        await ask(client, category="other", description=words) for words in ("My address", "My points")
    ]
    for ticket, hours in ((first, 26), (second, 25)):
        await later(container, ticket, hours=hours)
    await flow.sweep()
    alert = (await flow.alerts())["requests_waiting"]
    assert alert["text"].startswith("2 requests need")
    await answer(client, first, status="resolved", resolution="Done")
    await flow.sweep()
    alert = (await flow.alerts())["requests_waiting"]
    assert alert["text"].startswith("A request needs") and second["reference"] in alert["text"]


async def test_one_more_request_that_goes_up_stands_out_again(flow, client, container):
    """There is one alert for all of them. When somebody was on it, or had solved it, the next one changed only its text:
    no banner and no sound."""

    async def goes_up(words: str, hours: int) -> dict:
        ticket = await ask(client, category="other", description=words)
        await later(container, ticket, hours=hours)
        await flow.sweep()
        return ticket

    async def does(status: str) -> None:
        url = "/v1/admin/alerts/watch-requests_waiting"
        r = await client.post(url, json={"status": status}, headers=auth("support"))
        assert r.status_code == 200, r.text

    async def alert() -> dict | None:
        return (await flow.alerts()).get("requests_waiting")

    first = await goes_up("My address", 30)
    await does("in_progress")
    await flow.sweep()
    assert (await alert())["status"] == "in_progress", "nothing new"
    await goes_up("My points", 28)
    shown = await alert()
    assert shown["status"] == "open" and shown["text"].startswith("2 requests need")
    assert first["reference"] in shown["text"], "the oldest is named, and how long it waits counts"

    await does("resolved")  # although nobody has answered the two
    await flow.sweep()
    assert await alert() is None
    await goes_up("My receipt", 26)
    shown = await alert()
    assert shown["status"] == "open" and shown["text"].startswith("3 requests need")


async def test_no_two_requests_have_the_same_number(client, container, monkeypatch):
    from gudmeal_api.services import orders

    drawn = iter(["AAAAAA", "AAAAAA", "AAAAAA", "BBBBBB"])
    monkeypatch.setattr(orders, "short_code", lambda: next(drawn))
    first = await ask(client, category="other", description="About my address")
    second = await ask(client, category="other", description="About my points", who="customer2")
    assert (first["reference"], second["reference"]) == ("HELP-AAAAAA", "HELP-BBBBBB")


async def test_not_solved_after_all(flow, client, container):
    ticket = await ask(client, category="quality", description="The fish was not fresh")
    assert (await do(client, ticket, "rating", stars=5)).status_code == 409, "not solved yet"
    assert (await do(client, ticket, "reopen", text="Hello")).status_code == 409
    await answer(client, ticket, status="resolved", resolution="We told the shop")
    assert (await do(client, ticket, "rating", stars=2, comment="No money back")).json()["rating"] == 2
    assert (await do(client, ticket, "rating", stars=5)).status_code == 409, "once"

    r = await do(client, ticket, "reopen", text="I still want my money back")
    assert r.status_code == 200, r.text
    again = r.json()
    assert (again["status"], again["resolved_at"], again["rating"]) == ("open", None, None)
    assert again["messages"][-1]["text"] == "I still want my money back"
    team = await seen(client, ticket, "support")
    assert team["priority"] == "high" and team["reopened"] == 1
    assert "2 of 5" in team["notes"][-1]["text"]

    await answer(client, ticket, status="resolved", resolution="Refunded")
    await later(container, ticket, days=8)
    old = await seen(client, ticket)
    assert old["can"] == {"reply": False, "photo": False, "escalate": False, "reopen": False, "rate": True}
    r = await do(client, ticket, "reopen", text="And again")
    assert r.status_code == 409 and ticket["reference"] in r.json()["error"]["message"]


# ------------------------------------------------------------------------------------------- and refunds
async def test_a_refund_shows_on_its_ticket(flow, client):
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    ticket = await ask(client, order_id=order["id"], lines=[{"line": 0, "quantity": 1}])
    team = await answer(
        client,
        ticket,
        status="resolved",
        resolution="Sorry! We asked for your money back.",
        reason_code="missing_item",
        lines=[{"line": 0, "quantity": 1}],
    )
    assert team["refund"]["status"] == "requested" and team["refund"]["amount_kobo"] > 0
    theirs = await seen(client, ticket)
    assert theirs["refund"]["amount_kobo"] == team["refund"]["amount_kobo"]
    assert theirs["refund"]["status"] == "reviewing" and "decision_note" not in theirs["refund"]

    r = await client.post(
        f"/v1/admin/refunds/{team['refund']['id']}/decision",
        json={"approve": True},
        headers=auth("finance"),
    )
    assert r.status_code == 200, r.text
    assert (await seen(client, ticket))["refund"]["status"] == "paid_back"


async def test_an_order_that_never_came(flow, client, container):
    """'I did not receive it' stops the order and is on our team's list by itself. Then all of it goes back, or the order
    stands."""
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    url, words = f"/v1/orders/{order['id']}/dispute", {"reason": "Nobody came to my door"}
    assert (await client.post(url, json=words, headers=auth("customer2"))).status_code == 404
    r = await client.post(url, json=words, headers=auth("customer"))
    assert (r.status_code, r.json()["status"]) == (200, "disputed"), r.text
    [ticket] = (await client.get(MINE, headers=auth("customer"))).json()
    assert (ticket["category"], ticket["order_id"]) == ("not_received", order["id"])
    assert ticket["description"] == words["reason"] and ticket["reference"].startswith("HELP-")
    assert await desk(client) == [ticket["id"]]
    assert (await seen(client, ticket, "support"))["priority"] == "high"  # nobody has eaten yet
    # The shop does not read it as a complaint about its food.
    assert (await client.get(SHOP, headers=auth("kitchen"))).json() == []

    solved = {"status": "resolved", "resolution": "The photo shows another door. You get everything back"}
    await answer(client, ticket, **solved, refund_amount_kobo=order["breakdown"]["total_kobo"])
    [refund] = (await client.get("/v1/admin/refunds", headers=auth("finance"))).json()
    assert (refund["reason_code"], refund["ticket_id"]) == ("not_delivered", ticket["id"])
    r = await client.post(
        f"/v1/admin/refunds/{refund['id']}/decision", json={"approve": True}, headers=auth("finance")
    )
    assert r.status_code == 200, r.text
    after = await seen(client, ticket)
    assert (after["status"], after["refund"]["status"]) == ("resolved", "paid_back")
    assert (await flow.get(order["id"]))["status"] == "refunded"
    # Its event comes once more: still one ticket.
    again = {"order_id": order["id"], "event_id": ticket["id"], "actor_type": "customer", "metadata": words}
    await container.handlers.dispatch("order.disputed", again)
    assert len((await client.get(MINE, headers=auth("customer"))).json()) == 1

    # Somebody who had asked before does not get a second one, and here it did arrive.
    other = await flow.paid_order("customer2")
    await flow.deliver(other["id"], "customer2")
    asked = await ask(client, "customer2", category="not_received", order_id=other["id"])
    r = await client.post(f"/v1/orders/{other['id']}/dispute", json={}, headers=auth("customer2"))
    assert r.json()["status"] == "disputed"
    assert [t["id"] for t in (await client.get(MINE, headers=auth("customer2"))).json()] == [asked["id"]]
    r = await client.post(
        f"/v1/admin/orders/{other['id']}/transition",
        json={"to": "completed", "reason": "Their neighbour had it"},
        headers=auth("ops"),
    )
    assert (r.status_code, r.json()["status"]) == (200, "completed"), r.text
    # That is the answer to what they wrote. It is told once, and they can say that it is wrong.
    theirs = await seen(client, asked, "customer2")
    assert (theirs["status"], theirs["messages"][-1]["text"]) == ("resolved", COUNTS_AS_DONE)
    assert await desk(client, status="active") == []
    page = (await client.get(f"/v1/admin/orders/{other['id']}", headers=auth("ops"))).json()
    step = next(e for e in page["events"] if (e["from_status"], e["to_status"]) == ("disputed", "completed"))
    facts = {"event_id": step["id"], "from": "disputed", "to": "completed", "actor_type": "staff"}
    news = {"order_id": other["id"], **facts, "metadata": {}}
    await container.handlers.dispatch("order.completed", news)
    assert flow.told("customer2").count("Your request is solved") == 1
    assert (await do(client, asked, "reopen", "customer2", text="She has nothing")).status_code == 200
    await container.handlers.dispatch("order.completed", news)
    assert await desk(client, status="active") == [asked["id"]]


@pytest.mark.parametrize("agreed", [True, False])
async def test_a_refund_on_the_orders_page_answers_who_says_that_it_never_came(flow, client, agreed):
    """Their request stayed on the list, and went up as late, although the money was on its way."""
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    r = await client.post(f"/v1/orders/{order['id']}/dispute", json={}, headers=auth("customer"))
    assert r.status_code == 200, r.text
    [ticket] = (await client.get(MINE, headers=auth("customer"))).json()
    r = await client.post(
        f"/v1/admin/orders/{order['id']}/transition",
        json={"to": "refund_pending", "reason": "The photo shows another door"},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    theirs = await seen(client, ticket)
    assert (theirs["status"], theirs["messages"][-1]["text"]) == ("resolved", MONEY_ASKED_FOR)
    assert "Your request is solved" not in flow.told("customer")  # the refund has news of its own
    [refund] = (await client.get("/v1/admin/refunds", headers=auth("finance"))).json()
    r = await client.post(
        f"/v1/admin/refunds/{refund['id']}/decision",
        json={"approve": agreed, "note": "It is their own door"},
        headers=auth("finance"),
    )
    assert r.status_code == 200, r.text
    team = await seen(client, ticket, "support")
    assert team["status"] == ("resolved" if agreed else "open")
    if not agreed:
        assert team["notes"][-1]["text"] == "The refund was not approved: It is their own door"


async def test_saying_twice_that_it_never_came(flow, client):
    """The answer to the first tap was lost, or our team had stopped the order before."""

    async def never_came(order_id: str, words: str = "") -> None:
        r = await client.post(
            f"/v1/orders/{order_id}/dispute", json={"reason": words}, headers=auth("customer")
        )
        assert (r.status_code, r.json()["status"]) == (200, "disputed"), r.text

    async def about(order_id: str) -> list[dict]:
        mine = (await client.get(MINE, headers=auth("customer"))).json()
        return [await seen(client, t) for t in mine if t["order_id"] == order_id]

    first = (await flow.paid_order())["id"]
    await flow.deliver(first)
    for words in ("Nobody came", "Nobody came", "", "I was at home all evening"):
        await never_came(first, words)
    [ticket] = await about(first)
    assert ticket["description"] == "Nobody came"
    assert [m["text"] for m in ticket["messages"]] == ["I was at home all evening"]

    second = (await flow.paid_order())["id"]
    await flow.deliver(second)
    r = await client.post(
        f"/v1/admin/orders/{second}/transition",
        json={"to": "disputed", "reason": "The photo shows another door"},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    assert await about(second) == []
    await never_came(second)
    [ticket] = await about(second)
    assert ticket["category"] == "not_received" and ticket["description"] == "It never came"
    # Answered, the order is still under review, and they say it again: that must reach us too.
    await answer(client, ticket, status="resolved", resolution="Your neighbour has it")
    await never_came(second, "My neighbour has nothing")
    assert [t["status"] for t in await about(second)] == ["open", "resolved"]


async def test_a_refund_that_finance_refuses_opens_its_ticket_again(flow, client, container):
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    ticket = await ask(client, order_id=order["id"])
    team = await answer(
        client, ticket, status="resolved", resolution="You get ₦500 back", refund_amount_kobo=50_000
    )
    r = await client.post(
        f"/v1/admin/refunds/{team['refund']['id']}/decision",
        json={"approve": False, "note": "The photo shows the item"},
        headers=auth("finance"),
    )
    assert r.status_code == 200, r.text
    team = await seen(client, ticket, "support")
    assert (team["status"], team["priority"], team["resolved_at"]) == ("open", "high", None)
    assert team["notes"][-1]["text"] == "The refund was not approved: The photo shows the item"
    assert "The photo shows the item" not in str(await seen(client, ticket)), "our team tells them"
    # The same news again (Pub/Sub repeats itself) changes nothing.
    await container.support.on_refund_rejected(
        {"ticket_id": ticket["id"], "refund_id": team["refund"]["id"], "note": "The photo shows the item"}
    )
    assert len((await seen(client, ticket, "support"))["notes"]) == len(team["notes"])


async def test_a_ticket_about_a_payment_of_ones_own(flow, client):
    order = await flow.paid_order()
    ticket = await ask(
        client,
        category="payment",
        description="Paid, no order",
        payment_reference=order["payment_reference"],
    )
    assert ticket["payment_reference"] == order["payment_reference"]
    assert await desk(client, q=order["payment_reference"]) == [ticket["id"]]
    # Their bank's message shows this reference; what they wrote about the order is found with it, too.
    other = await ask(client, order_id=order["id"])
    assert await desk(client, q=order["payment_reference"]) == [other["id"], ticket["id"]]
    r = await client.post(
        MINE,
        json={
            "category": "payment",
            "description": "Mine?",
            "payment_reference": order["payment_reference"],
        },
        headers=auth("customer2"),
    )
    assert r.status_code == 404


# ------------------------------------------------------------------------------------------- our team's desk
async def test_finding_and_sharing_out_the_work(flow, client, container):
    order = await flow.paid_order()
    first = await ask(client, order_id=order["id"])
    rider = await ask(client, category="rider", description="The rider went past my house")
    done = await ask(client, category="account", description="Please change my name")
    await answer(client, done, status="closed")

    assert await desk(client, status="active") == [rider["id"], first["id"]], "the more urgent first"
    assert await desk(client, status="closed") == [done["id"]]
    assert await desk(client, category="rider") == [rider["id"]]
    assert await desk(client, restaurant_id="r-jollof-junction") == [first["id"]]
    assert set(await desk(client)) == {first["id"], rider["id"], done["id"]}
    for q in (
        first["reference"],
        first["reference"].removeprefix("HELP-").lower(),
        f"#{order['short_code']}",
        order["id"],
        first["id"],
    ):
        assert await desk(client, q=q) == [first["id"]], q
    assert await desk(client, q="HELP-ZZZZZZ") == []
    assert await desk(client, before=first["created_at"]) == []

    # Whoever acts first has it; it can go to a colleague, or back to everybody.
    assert (await answer(client, first, note="Looking"))["assigned_to"] is None, "a note is not taking it on"
    mine = await answer(client, first, status="in_progress")
    assert mine["assigned_to"] == PRINCIPALS["support"].uid
    assert await desk(client, assigned_to="me") == [first["id"]]
    ops = PRINCIPALS["ops"]
    container.identity.claims[ops.uid] = {"roles": ["operations_manager"]}
    container.identity.users[ops.uid] = {"uid": ops.uid, "name": "Ngozi"}
    theirs = await answer(client, first, assigned_to=ops.uid)
    assert (theirs["assigned_to"], theirs["assigned_name"]) == (ops.uid, "Ngozi")
    assert (await answer(client, first, resolution="Hello", who="support"))["assigned_name"] == "Ngozi"
    assert await desk(client, assigned_to="me") == []
    r = await client.patch(
        f"{DESK}/{first['id']}",
        json={"assigned_to": PRINCIPALS["customer"].uid},
        headers=auth("support"),
    )
    assert r.status_code == 422, "not one of us"
    assert (await answer(client, first, assigned_to=None))["assigned_to"] is None
    # Alerts of the order watch are not tickets; they show only when they are asked for.
    r = await client.post(
        "/v1/admin/incidents",
        json={"title": "Flood", "description": "Third Mainland Bridge is closed", "priority": "high"},
        headers=auth("ops"),
    )
    assert r.status_code == 201, r.text
    assert r.json()["id"] not in await desk(client)
    assert await desk(client, category="operations") == [r.json()["id"]]


async def test_who_asks_is_kept_apart(flow, client):
    order = await flow.paid_order()
    name = await flow.take((await flow.accept(order["id"]))["id"])
    of_rider = await ask(client, name, category="shop", description="The shop makes me wait", role="rider")
    of_shop = await ask(
        client,
        "owner",
        category="payment",
        description="My payout is late",
        role="shop",
        restaurant_id="r-jollof-junction",
    )
    assert of_shop["category_label"] == "Pay and payouts"
    assert (await seen(client, of_rider, "support"))["opened_by_role"] == "rider"
    lists = {
        role: (await client.get(MINE, params={"role": role}, headers=auth(name))).json()
        for role in ("rider", "customer")
    }
    assert [t["id"] for t in lists["rider"]] == [of_rider["id"]] and lists["customer"] == []
    about = await ask(client, name, category="rider", description="Wrong address", order_id=order["id"])
    known = await seen(client, about, "support")
    assert known["opened_by_role"] == "rider", "known from the order"
    [row] = [t for t in (await client.get(DESK, headers=auth("support"))).json() if t["id"] == about["id"]]
    assert row["rider_name"] == known["rider_name"] == PRINCIPALS[name].name
    for who, body in (
        ("customer", {"role": "rider"}),
        ("customer", {"role": "shop", "restaurant_id": "r-jollof-junction"}),
        ("owner", {"role": "shop", "restaurant_id": "g-freshbasket"}),
    ):
        r = await client.post(
            MINE, json={"category": "other", "description": "Hello", **body}, headers=auth(who)
        )
        assert r.status_code == 403, body


async def test_how_the_desk_is_doing(flow, client, container):
    good, slow, never = [
        await ask(client, category="other", description=f"Question number {n}") for n in range(3)
    ]
    await later(container, good, minutes=30)
    await answer(client, good, status="resolved", resolution="Here you are")
    await do(client, good, "rating", stars=5)
    await later(container, slow, hours=30)
    await answer(client, slow, resolution="Sorry for the wait")
    await later(container, never, hours=30)
    r = await client.get("/v1/admin/support/stats", headers=auth("support"))
    assert r.status_code == 200, r.text
    stats = r.json()
    assert (stats["opened"], stats["solved"], stats["overdue"]) == (3, 1, 1)
    assert stats["on_time_percent"] == 33 and stats["rating"] == 5.0
    assert 900 < stats["first_answer_minutes"] < 930, "the middle of 30 and 1800 minutes"
    assert stats["by_category"] == [{"category": "other", "label": "Something else", "count": 3}]
    [person] = stats["by_person"]
    assert (person["requests"], person["solved"], person["rating"]) == (2, 1, 5.0)
    assert (await client.get("/v1/admin/support/stats", headers=auth("finance"))).status_code == 403


async def test_our_own_targets_count(flow, client, container):
    await flow.limits(support={"first_answer_minutes": {"normal": 60, "high": 30}})
    ticket = await ask(client, category="other", description="How long do you take?")
    assert ticket["answer_text"] == "We aim to answer within an hour."
    await later(container, ticket, minutes=61)
    assert await desk(client, overdue=True) == [ticket["id"]]
    url = "/v1/admin/config/operations"
    doc = (await client.get(url, headers=auth("admin"))).json()
    assert doc["support"]["first_answer_minutes"] == {"urgent": 15, "high": 30, "normal": 60, "low": 2880}
    doc["support"]["solve_hours"] = {"urgent": 48, "high": 2}
    r = await client.put(url, json=doc, headers=auth("admin"))
    assert r.status_code == 422, "what is more urgent can't have more time"
