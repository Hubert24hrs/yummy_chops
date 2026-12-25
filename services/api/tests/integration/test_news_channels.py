"""The list of notices in an account, what people choose to hear, and the other ways news goes out (ADR-0044)."""

from __future__ import annotations

import logging

import pytest
from pydantic import SecretStr
from test_phone_notices import FakeGoogle, register

from conftest import ADDRESS, PRINCIPALS, auth
from gudmeal_api.domain.notices import Notice, Way
from gudmeal_api.logging_setup import JsonFormatter
from gudmeal_api.services.channels import Channels, NotSent
from gudmeal_api.services.notices import MANY, RETRY_AFTER, TASK_SEND_NOTICE

ADA = PRINCIPALS["customer"].uid
RIDER = PRINCIPALS["rider1"].uid
SHOP = "r-jollof-junction"


class FakeWay:
    """A provider that writes down what it was given, or refuses."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, ...]] = []
        self.problem: Exception | None = None

    async def send(self, *message: str) -> None:
        if self.problem:
            raise self.problem
        self.sent.append(message)

    def to(self) -> list[str]:
        return [message[0] for message in self.sent]


@pytest.fixture
def ways(container) -> Channels:
    channels = Channels(sms=FakeWay(), email=FakeWay(), whatsapp=FakeWay())
    container.notifier.channels = channels
    container.identity.users[ADA] = {"uid": ADA, "email": "ada@example.com", "email_verified": True}
    return channels


async def send(container) -> int:
    return await container.tasks.run_all(TASK_SEND_NOTICE)


async def choose(client, who: str = "customer", **choices: bool) -> dict:
    r = await client.patch("/v1/me/profile", json={"notices": choices}, headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()["notices"]


async def tell(container, kind: Notice = Notice.ORDER, uid: str = ADA, also=(), **data: str) -> None:
    await container.notifier.notify_user(uid, "Some news", "It is about this", data, kind=kind, also=also)


# ---------------------------------------------------------------------------------------- the list
async def test_the_list_and_its_dot(client, container):
    for kind, uid in (
        (Notice.ORDER, ADA),
        (Notice.REWARDS, ADA),
        (Notice.JOB, ADA),
        (Notice.ORDER, PRINCIPALS["customer2"].uid),
    ):
        await tell(container, kind, uid, order_id="o1")
    url, me = "/v1/me/notifications", auth("customer")
    listed = (await client.get(url, headers=me)).json()
    assert [n["kind"] for n in listed] == ["job", "rewards", "order"]  # the newest first
    assert set(listed[0]) == {"id", "kind", "title", "body", "data", "created_at", "read_at"}
    in_app = (await client.get(url, params={"app": "customer"}, headers=me)).json()
    assert [n["kind"] for n in in_app] == ["rewards", "order"]  # a rider's job is not for this app

    async def unread(**params) -> int:
        return (await client.get(f"{url}/unread", params=params, headers=me)).json()["unread"]

    assert (await unread(), await unread(app="customer"), await unread(app="rider")) == (3, 2, 1)
    r = await client.post(f"{url}/read", json={"ids": [listed[1]["id"], "somebody-elses"]}, headers=me)
    assert r.json() == {"unread": 2}
    r = await client.post(f"{url}/read", json={"app": "customer"}, headers=me)
    assert r.json() == {"unread": 0} and (await unread(), await unread(app="rider")) == (1, 1)
    assert (await client.post(f"{url}/read", json={}, headers=me)).json() == {"unread": 0}
    again = (await client.get(url, headers=me)).json()
    assert all(n["read_at"] for n in again) and await unread() == 0
    other = (await client.get(f"{url}/unread", headers=auth("customer2"))).json()
    assert other == {"unread": 1}
    assert (await client.get(url)).status_code == 401


async def test_a_busy_riders_list_and_dot(client, container):
    """Hundreds of offers do not hide the news, and more unread news than is counted can all be read."""
    for n in range(130):
        await tell(container, Notice.JOB_OFFER, RIDER, assignment_id=f"a{n}")
    await tell(container, Notice.ORDER, RIDER, order_id="mine")
    for n in range(MANY + 20):
        await tell(container, Notice.JOB, RIDER, order_id=f"o{n}")
    url, me = "/v1/me/notifications", auth("rider1")

    async def unread(app: str) -> int:
        return (await client.get(f"{url}/unread", params={"app": app}, headers=me)).json()["unread"]

    assert (await unread("customer"), await unread("rider")) == (1, MANY)
    [mine] = (await client.get(url, params={"app": "customer"}, headers=me)).json()
    jobs = (await client.get(url, params={"app": "rider"}, headers=me)).json()
    assert len(jobs) == 50 and {n["kind"] for n in jobs} == {"job"}, "an offer is over after some seconds"
    r = await client.post(f"{url}/read", json={"ids": [mine["id"]], "app": "customer"}, headers=me)
    assert r.json() == {"unread": 0}
    assert (await client.post(f"{url}/read", json={"app": "rider"}, headers=me)).json() == {"unread": 0}
    assert (await unread("customer"), await unread("rider")) == (0, 0)


async def test_the_log_does_not_say_what_somebody_bought(client, container, caplog):
    caplog.set_level(logging.INFO)
    await container.notifier.notify_user(ADA, "Paracetamol is sold out", "Leave it out?", kind=Notice.ORDER)
    written = "\n".join(JsonFormatter().format(line) for line in caplog.records)
    assert ADA in written and "Paracetamol" not in written


# ------------------------------------------------------------------------------------- their choices
async def test_choices_change_one_at_a_time(client, container):
    first = {"rewards": True, "email": True, "sms": True, "whatsapp": False}
    assert (await client.get("/v1/me/profile", headers=auth("customer"))).json()["notices"] == first
    assert await choose(client, rewards=False) == {**first, "rewards": False}
    assert await choose(client, whatsapp=True) == {**first, "rewards": False, "whatsapp": True}
    r = await client.patch("/v1/me/profile", json={"display_name": "Ada"}, headers=auth("customer"))
    assert r.json()["notices"] == {**first, "rewards": False, "whatsapp": True}
    kept = await container.repos.customers.get(ADA)
    assert kept is not None and kept.notices.whatsapp and not kept.notices.rewards


async def test_points_can_be_quiet_but_orders_cannot(client, container):
    container.notifier.sender = google = FakeGoogle()
    await register(client, "customer", "ada-phone-1")
    await choose(client, rewards=False)
    for kind in (Notice.REWARDS, Notice.PLUS, Notice.ORDER, Notice.SUPPORT):
        await tell(container, kind)
    await send(container)
    assert [m.data["kind"] for _, m in google.sent] == ["order", "support"]
    listed = (await client.get("/v1/me/notifications", headers=auth("customer"))).json()
    assert len(listed) == 4  # nothing is lost: it waits in the list


async def test_only_ways_that_are_set_up_are_offered(client, container, ways):
    assert (await client.get("/v1/config/public")).json()["notices"] == {
        "email": True,
        "sms": True,
        "whatsapp": True,
    }
    container.notifier.channels = Channels()
    offered = (await client.get("/v1/config/public")).json()["notices"]
    assert offered == {"email": False, "sms": False, "whatsapp": False}


# ------------------------------------------------------------------------------------- the other ways
async def test_a_shop_that_calls_off_an_order(flow, client, container, ways):
    """No app, only the number given at checkout and a confirmed address: both hear that no food is coming."""
    order = await flow.paid_order()
    await send(container)
    assert ways.sms.sent == [] and ways.email.sent == []  # everyday news stays in the app
    r = await client.post(
        f"/v1/partner/restaurants/{SHOP}/orders/{order['id']}/reject",
        json={"reason": "The gas is finished"},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text
    await send(container)
    [(number, text)] = ways.sms.sent
    assert number == "2348011111111"
    assert text.startswith("Yummy Chops: Order cancelled.") and "₦" not in text
    (address, title, body, link), *more = ways.email.sent
    assert (address, title) == ("ada@example.com", "Order cancelled") and body
    assert link.endswith(f"/orders/{order['id']}")
    assert all(title.startswith("Refund") for _, title, *_ in more)

    seen = (await client.get(f"/v1/admin/orders/{order['id']}", headers=auth("support"))).json()
    [told] = [n for n in seen["notices"] if n["title"] == "Order cancelled"]
    assert set(told["sent"]) == {"sms", "email"}  # the team sees how they were told


async def test_who_cancels_themselves_needs_no_message(flow, client, container, ways):
    order = await flow.paid_order()
    r = await client.post(
        f"/v1/orders/{order['id']}/cancel", json={"reason": "Changed my mind"}, headers=auth("customer")
    )
    assert r.status_code == 200, r.text
    await send(container)
    assert ways.sms.sent == []


async def test_something_is_sold_out_and_they_have_to_choose(flow, client, container, ways):
    """It can't wait until they look at the website again (ADR-0046)."""
    order = await flow.paid_order()
    await flow.accept(order["id"])
    await send(container)
    before = len(ways.sms.sent)
    r = await client.post(
        f"/v1/partner/restaurants/{SHOP}/orders/{order['id']}/changes",
        json={"line": 1, "item_id": f"{SHOP}-drink-0", "quantity": 2},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text
    await send(container)
    [(number, text)] = ways.sms.sent[before:]
    assert number == "2348011111111" and text.startswith("Yummy Chops: Chapman is sold out.")
    # An answer that is no longer wanted is not asked for.
    await flow.later(order["id"], minutes=9)
    question = (await flow.get(order["id"]))["changes"][0]
    await container.changes.time_is_up({"order_id": order["id"], "change_id": question["id"]})
    await send(container)
    assert len(ways.sms.sent) == before + 1


async def test_the_rider_outside_and_the_receipt(flow, client, container, ways):
    order = await flow.paid_order()
    r = await client.patch(
        f"/v1/orders/{order['id']}/instructions",
        json={"contact_phone": "0802 222 2222"},
        headers=auth("customer"),
    )
    assert r.status_code == 200, r.text
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    await flow.ready(order["id"])
    await flow.collect(order["id"], rider)
    r = await client.post(
        f"/v1/rider/deliveries/{order['id']}/arrived", json={"where": "door"}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text
    await send(container)
    [(number, text)] = ways.sms.sent
    assert number == "2348022222222" and "outside" in text.lower()  # whoever receives it
    code = (await flow.codes(order["id"]))["delivery_code"]
    r = await client.post(
        f"/v1/rider/deliveries/{order['id']}/deliver", json={"code": code}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text
    await send(container)
    assert [title for _, title, *_ in ways.email.sent] == ["Delivered"] and len(ways.sms.sent) == 1


async def test_people_with_the_app_get_no_text_message(client, container, ways):
    container.notifier.sender = google = FakeGoogle()
    await register(client, "customer", "ada-phone-1")
    await tell(container, also=(Way.SMS, Way.EMAIL))
    await send(container)
    assert len(google.sent) == 1 and ways.sms.sent == [] and ways.email.to() == ["ada@example.com"]


async def test_an_address_nobody_confirmed_gets_nothing(client, container, ways):
    container.identity.users[ADA]["email_verified"] = False
    await tell(container, also=(Way.EMAIL,))
    container.identity.users.pop(ADA)
    await tell(container, also=(Way.EMAIL,))
    await send(container)
    assert ways.email.sent == []


async def test_whatsapp_needs_a_yes_and_a_connected_number(client, container, ways):
    await tell(container)
    await send(container)
    await choose(client, whatsapp=True)
    await tell(container)
    await send(container)
    assert ways.whatsapp.sent == []  # not connected yet
    await container.repos.store.set(f"whatsapp_accounts/{ADA}", {"uid": ADA, "wa_id": "2348030000009"})
    await tell(container)
    await tell(container, Notice.REWARDS)  # orders and answers only
    await send(container)
    assert ways.whatsapp.sent == [("2348030000009", "Some news", "It is about this")]


async def test_an_e_mail_leads_to_where_it_was_asked(client, container, ways):
    for about in (
        {"order_id": "o1"},
        {"ticket_id": "t1", "role": "customer"},
        {"ticket_id": "t2", "role": "shop", "restaurant_id": SHOP},
        {"ticket_id": "t3", "role": "shop"},
        {"ticket_id": "t4", "role": "rider"},
    ):
        await tell(container, Notice.SUPPORT, **about)
    await send(container)
    assert [link for *_, link in ways.email.sent] == [
        "http://localhost:3000/orders/o1",
        "http://localhost:3000/support",
        f"http://localhost:3001/r/{SHOP}/help",
        "http://localhost:3001/",
        None,  # theirs is in the rider app
    ]


async def test_what_was_switched_off_stays_off(client, container, ways):
    await choose(client, email=False, sms=False)
    await tell(container, also=(Way.SMS, Way.EMAIL))
    await send(container)
    assert ways.sms.sent == [] and ways.email.sent == []
    await choose(client, sms=True)
    await tell(container, also=(Way.SMS, Way.EMAIL))
    await send(container)
    assert ways.sms.to() == ["2348011111111"] and ways.email.sent == []


async def test_nothing_goes_out_twice(container, ways):
    """The queue may run a task again, also while the first run is not over."""
    await tell(container, also=(Way.EMAIL,))
    again = [t for t in container.tasks.tasks if t[0] == TASK_SEND_NOTICE and t[1].get("way") == "email"]
    container.tasks.tasks += again * 2
    await send(container)
    assert len(ways.email.sent) == 1


async def test_a_provider_that_does_not_answer_is_asked_again(container, ways):
    ways.email.problem = NotSent("busy", again=True)
    await tell(container, also=(Way.EMAIL,))
    await send(container)
    [(_, task, delay)] = [t for t in container.tasks.tasks if t[0] == TASK_SEND_NOTICE]
    assert (task["way"], task["attempt"], delay) == ("email", 1, RETRY_AFTER[0])
    ways.email.problem = None
    await send(container)
    assert ways.email.to() == ["ada@example.com"]

    ways.email.problem = NotSent("no such address", again=False)
    await tell(container, also=(Way.EMAIL,))
    await send(container)
    assert not [t for t in container.tasks.tasks if t[0] == TASK_SEND_NOTICE]
    latest = (await container.notifier.latest(ADA, 1))[0]
    assert latest["sent"] == {}  # it is not said to have gone out


# --------------------------------------------------------------------------------------- masked calls
async def test_customer_and_rider_call_our_number(flow, client, container):
    ours, token = "+2342010000000", {"X-Call-Token": "a-long-secret-of-the-phone-provider"}
    ring = {"caller": "0803 000 0001"}
    r = await client.post("/v1/webhooks/calls", json=ring, headers=token)
    assert r.status_code == 404  # not set up

    container.settings.call_masking_secret = SecretStr(token["X-Call-Token"])
    container.calls.number = container.dispatch.call_number = ours
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    profile = await container.repos.riders.get(PRINCIPALS[rider].uid)
    theirs = order["delivery_address"]["contact_phone"]
    assert (await flow.get(order["id"]))["rider"]["phone"] == ours
    [job] = (await client.get("/v1/rider/deliveries", headers=auth(rider))).json()
    assert job["delivery_address"]["contact_phone"] == ours
    [trip] = (await client.get("/v1/rider/trip", headers=auth(rider))).json()["trips"]
    assert trip["stops"][-1]["phone"] == ours

    async def call(number: str, headers=token) -> dict:
        r = await client.post("/v1/webhooks/calls", json={"caller": number}, headers=headers)
        assert r.status_code == 200, r.text
        return r.json()

    assert (await call(profile.phone))["connect_to"] == theirs
    assert (await call(theirs))["connect_to"] == profile.phone
    stranger = await call("+2348099999999")
    assert stranger["connect_to"] is None and "Yummy Chops" in stranger["say"]
    for headers in ({}, {"X-Call-Token": "guess"}):
        r = await client.post("/v1/webhooks/calls", json=ring, headers=headers)
        assert r.status_code == 401
    # Once it is delivered nobody is put through to anybody.
    await flow.ready(order["id"])
    await flow.collect(order["id"], rider)
    code = (await flow.codes(order["id"]))["delivery_code"]
    await client.post(f"/v1/rider/deliveries/{order['id']}/deliver", json={"code": code}, headers=auth(rider))
    assert (await call(theirs))["connect_to"] is None
    assert ADDRESS["contact_phone"]
