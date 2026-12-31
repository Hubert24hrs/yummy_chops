"""Notices on phones (ADR-0037): which phones are told, what they get, and what happens when they cannot be reached."""

from __future__ import annotations

import logging
from datetime import timedelta

import pytest

from conftest import PRINCIPALS, auth
from gudmeal_api.domain.notices import Notice, PhoneApp
from gudmeal_api.services.notices import (
    MAX_PHONES,
    RETRY_AFTER,
    TASK_SEND_NOTICE,
    PushOutcome,
    PushResult,
    phone_key,
    utcnow,
)

CUSTOMER = PRINCIPALS["customer"].uid


class FakeGoogle:
    """Keeps what was sent; `answers` says what happens to a phone (sent, when nothing is said)."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, object]] = []
        self.answers: dict[str, PushOutcome] = {}
        self.down = False

    async def send(self, message, installation_ids):
        if self.down:
            raise ConnectionError("Google is not answering")
        results = []
        for phone in installation_ids:
            outcome = self.answers.get(phone, PushOutcome.SENT)
            if outcome == PushOutcome.SENT:
                self.sent.append((phone, message))
            results.append(PushResult(outcome, "" if outcome == PushOutcome.SENT else outcome.value))
        return results

    def titles(self, phone: str) -> list[str]:
        return [m.title for p, m in self.sent if p == phone]


@pytest.fixture
def google(container) -> FakeGoogle:
    container.notifier.sender = FakeGoogle()
    return container.notifier.sender


async def register(client, who: str, phone: str, app: str = "customer") -> None:
    r = await client.post(
        "/v1/me/devices",
        json={"installation_id": phone, "app": app, "platform": "android"},
        headers=auth(who),
    )
    assert r.status_code == 204, r.text


async def send(container) -> int:
    return await container.tasks.run_all(TASK_SEND_NOTICE)


async def owner_of(container, phone: str) -> str | None:
    record = await container.repos.push_devices.get(phone_key(phone))
    return record.uid if record else None


async def test_an_order_tells_the_customers_phone(flow, client, container, google):
    await register(client, "customer", "ada-phone-1")
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    assert google.sent == []  # the steps themselves did not wait for Google
    await send(container)
    # Late tasks: only the newest news about the order goes out, in place of whatever the phone shows of it.
    [(phone, message)] = google.sent
    assert (phone, message.title) == ("ada-phone-1", "Delivered")
    assert message.channel == "orders_v1" and message.urgent and message.tag == f"order-{order['id']}"
    assert message.data["kind"] == "order" and message.data["order_id"] == order["id"]
    assert timedelta(0) < message.lifetime <= timedelta(hours=2)


async def test_each_step_is_told_as_it_happens(flow, client, container, google):
    await register(client, "customer", "ada-phone-1")
    order = await flow.paid_order()
    await send(container)
    r = await client.post(
        f"/v1/partner/restaurants/r-jollof-junction/orders/{order['id']}/accept",
        json={"prep_minutes": 10},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200
    await send(container)
    assert google.titles("ada-phone-1")[-1] == "Order accepted"


async def test_an_event_that_comes_twice_is_told_once(client, container, google):
    await register(client, "customer", "ada-phone-1")
    for payment in ("one", "one", "two"):
        await container.notifier.notify_user(
            CUSTOMER, "Plus is on", f"Payment {payment}", kind=Notice.PLUS, once=f"plus:{payment}"
        )
    await send(container)
    assert [m.body for _, m in google.sent] == ["Payment one", "Payment two"]
    # A queue may also run one task twice: the copy takes the first one's place on the phone.
    assert len({m.tag for _, m in google.sent}) == 2 and None not in {m.tag for _, m in google.sent}


async def test_a_notice_saved_but_never_queued_goes_out_with_the_next_event(client, container, google):
    """The server stopped between saving a notice and handing it over; Pub/Sub sends the event again."""

    class Stopped:
        async def enqueue(self, *_args, **_kw) -> None:
            raise ConnectionError("the server is gone")

    await register(client, "customer", "ada-phone-1")
    queue, container.notifier.tasks = container.notifier.tasks, Stopped()
    for _ in range(3):
        await container.notifier.notify_user(CUSTOMER, "Plus is on", "Enjoy", kind=Notice.PLUS, once="plus:1")
        container.notifier.tasks = queue
    await send(container)
    assert google.titles("ada-phone-1") == ["Plus is on"]


async def test_an_order_that_was_never_paid_says_which_one(flow, client, container, google):
    await register(client, "customer", "ada-phone-1")
    order = await flow.order()
    await container.orders.expire_unpaid({"order_id": order["id"]})
    await send(container)
    [(_, message)] = google.sent
    assert message.title == "Not paid in time"
    assert order["short_code"] in message.body and "not sent to Jollof Junction" in message.body


async def test_a_refund_finance_has_not_agreed_to_is_not_promised(flow, client, container, google):
    await register(client, "customer", "ada-phone-1")
    order = await flow.paid_order()
    r = await client.post(
        f"/v1/admin/orders/{order['id']}/transition",
        json={"to": "refund_pending", "reason": "The shop called: no gas"},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    await send(container)
    [(_, message)] = google.sent
    assert message.title == "Order cancelled" and "We are checking your refund" in message.body
    assert "money back" not in message.body


async def test_nothing_is_queued_without_a_way_to_send(flow, client, container):
    await register(client, "customer", "ada-phone-1")
    await flow.paid_order()
    assert [t for t in container.tasks.tasks if t[0] == TASK_SEND_NOTICE] == []


async def test_the_shops_news_do_not_go_to_the_owners_own_phone(flow, client, container, google):
    """There is no app for shops: their website is told (below)."""
    await register(client, "owner", "emeka-eats-1", "customer")
    await flow.paid_order()
    await send(container)
    assert google.sent == []
    assert any(n.kind == Notice.SHOP for n in container.notifier.sent)  # still in their inbox


async def test_a_notice_only_goes_to_the_app_it_is_for(client, container, google):
    """One person can use both apps with one account."""
    await register(client, "rider1", "chidi-eats-1", "customer")
    await register(client, "rider1", "chidi-rides-1", "rider")
    uid = PRINCIPALS["rider1"].uid
    await container.notifier.notify_user(uid, "Withdrawal paid", "₦5,000", kind=Notice.RIDER_PAYOUT)
    await container.notifier.notify_user(uid, "Plus renewed", "Until Sunday", kind=Notice.PLUS)
    await container.notifier.notify_user(uid, "Answer", "Done", {"ticket_id": "t1"}, kind=Notice.SUPPORT)
    await send(container)
    assert google.titles("chidi-rides-1") == ["Withdrawal paid", "Answer"]
    assert google.titles("chidi-eats-1") == ["Plus renewed", "Answer"]


async def test_a_phone_belongs_to_whoever_signed_in_last(client, container, google):
    await register(client, "customer", "shared-phone")
    await register(client, "customer2", "shared-phone")
    # The first person's goodbye arrives late: it must not take the phone from the second.
    r = await client.post(
        "/v1/me/devices/forget", json={"installation_id": "shared-phone"}, headers=auth("customer")
    )
    assert r.status_code == 204
    assert await owner_of(container, "shared-phone") == PRINCIPALS["customer2"].uid
    await container.notifier.notify_user(CUSTOMER, "Refunded", "Private", kind=Notice.PLUS)
    await send(container)
    assert google.sent == []


async def test_signing_out_forgets_the_phone(client, container):
    await register(client, "customer", "ada-phone-1")
    for _ in range(2):  # saying it twice is fine
        r = await client.post(
            "/v1/me/devices/forget", json={"installation_id": "ada-phone-1"}, headers=auth("customer")
        )
        assert r.status_code == 204
    assert await owner_of(container, "ada-phone-1") is None


async def test_registering_again_keeps_one_record(client, container):
    await register(client, "customer", "ada-phone-1")
    first = await container.repos.push_devices.get(phone_key("ada-phone-1"))
    await register(client, "customer", "ada-phone-1")
    [again] = await container.repos.push_devices.find(where=[("uid", "==", CUSTOMER)])
    assert again.created_at == first.created_at and again.seen_at >= first.seen_at


async def test_the_phone_not_seen_for_longest_makes_room(client, container):
    for n in range(MAX_PHONES + 1):
        await register(client, "customer", f"ada-phone-{n}")
    kept = {p.installation_id for p in await container.notifier.phones(CUSTOMER, [PhoneApp.CUSTOMER])}
    assert kept == {f"ada-phone-{n}" for n in range(1, MAX_PHONES + 1)}


@pytest.mark.parametrize(
    "body",
    [
        {"installation_id": "short", "app": "customer", "platform": "android"},
        {"installation_id": "x" * 5000, "app": "customer", "platform": "android"},
        {"installation_id": "ada-phone-1", "app": "admin", "platform": "android"},
        {"token": "push-token-123456", "platform": "android"},
    ],
)
async def test_what_is_not_a_phone_is_refused(client, body):
    assert (await client.post("/v1/me/devices", json=body, headers=auth("customer"))).status_code == 422
    assert (await client.post("/v1/me/devices", json=body)).status_code in (401, 403)


async def test_why_a_phone_cannot_be_told_is_in_our_log(client, caplog):
    caplog.set_level(logging.INFO, logger="gudmeal_api")
    problem = {"app": "rider", "platform": "android", "reason": "SERVICE_NOT_AVAILABLE"}
    url = "/v1/me/devices/problem"
    assert (await client.post(url, json=problem, headers=auth("rider1"))).status_code == 204
    [record] = [r for r in caplog.records if r.message == "phone cannot be told"]
    assert record.levelno == logging.WARNING
    assert record.extra_fields == {**problem, "uid": PRINCIPALS["rider1"].uid}

    assert (await client.post(url, json=problem)).status_code in (401, 403)
    for wrong in ({"reason": ""}, {"reason": "x" * 301}, {"app": "admin"}):
        r = await client.post(url, json={**problem, **wrong}, headers=auth("rider1"))
        assert r.status_code == 422


async def test_only_phones_that_are_gone_are_forgotten(client, container, google):
    for phone in ("phone-gone", "phone-busy", "phone-refused", "phone-fine"):
        await register(client, "customer", phone)
    google.answers = {
        "phone-gone": PushOutcome.GONE,
        "phone-busy": PushOutcome.BUSY,
        "phone-refused": PushOutcome.REFUSED,
    }
    await container.notifier.notify_user(CUSTOMER, "Plus renewed", "Until Sunday", kind=Notice.PLUS)
    await send(container)
    assert google.titles("phone-fine") == ["Plus renewed"]
    assert await owner_of(container, "phone-gone") is None
    assert await owner_of(container, "phone-busy") == CUSTOMER
    assert await owner_of(container, "phone-refused") == CUSTOMER

    # Only the phone Google was too busy for is tried again, a minute later; the others were told already.
    [(_, payload, delay)] = [t for t in container.tasks.tasks if t[0] == TASK_SEND_NOTICE]
    assert payload["phones"] == [phone_key("phone-busy")] and delay == RETRY_AFTER[0] >= 60
    google.answers = {}
    await send(container)
    assert google.titles("phone-busy") == ["Plus renewed"] == google.titles("phone-fine")


async def test_a_phone_that_is_back_meanwhile_is_kept(client, container, google):
    """Google calls it gone while its app registers again."""
    await register(client, "customer", "ada-phone-1")
    google.answers = {"ada-phone-1": PushOutcome.GONE}
    ask_google = google.send

    async def slowly(message, installation_ids):
        results = await ask_google(message, installation_ids)
        await register(client, "customer", "ada-phone-1")
        return results

    google.send = slowly
    await container.notifier.notify_user(CUSTOMER, "Plus renewed", "Until Sunday", kind=Notice.PLUS)
    assert await send(container) == 1
    assert await owner_of(container, "ada-phone-1") == CUSTOMER


async def test_trying_again_ends(client, container, google):
    await register(client, "customer", "ada-phone-1")
    google.down = True
    await container.notifier.notify_user(CUSTOMER, "Plus renewed", "Until Sunday", kind=Notice.PLUS)
    rounds = 0
    while await send(container):
        rounds += 1
    assert rounds == 1 + len(RETRY_AFTER)
    assert (
        await owner_of(container, "ada-phone-1") == CUSTOMER
    )  # a bad day at Google costs nobody their notices


async def test_a_queue_that_is_down_does_not_stop_the_order(flow, client, container, google):
    await register(client, "customer", "ada-phone-1")
    enqueue = container.tasks.enqueue

    async def broken(path, payload, *, delay_seconds=0):
        if path == TASK_SEND_NOTICE:
            raise ConnectionError("no queue")
        await enqueue(path, payload, delay_seconds=delay_seconds)

    container.tasks.enqueue = broken
    order = await flow.paid_order()
    assert (await flow.deliver(order["id"]))["status"] in ("delivered", "completed")


async def test_the_sweep_sends_what_the_queue_did_not_take(flow, client, container, google, monkeypatch):
    await register(client, "customer", "ada-phone-1")

    async def down(*args, **kw):
        raise ConnectionError("the queue is not answering")

    with monkeypatch.context() as broken:
        broken.setattr(container.tasks, "enqueue", down)
        for title in ("New", "Old", "Too late"):
            await container.notifier.notify_user(CUSTOMER, title, "Hello", kind=Notice.ORDER)
    notes = {n.title: n for n in await container.repos.notifications.find(limit=50)}
    ago = {"New": timedelta(minutes=3), "Old": timedelta(hours=2), "Too late": timedelta(minutes=3)}
    for title, note in notes.items():
        assert note.queued_at is None
        until = utcnow() - timedelta(minutes=1) if title == "Too late" else note.push_until
        await container.repos.notifications.update(
            note.id, {"created_at": utcnow() - ago[title], "push_until": until}
        )
    assert (await flow.sweep())["notices_sent"] == 1
    await send(container)
    assert google.titles("ada-phone-1") == ["New"]
    assert (await flow.sweep())["notices_sent"] == 0  # and once


async def test_what_the_version_before_sent_is_not_sent_again(client, container, google):
    """It wrote no `ways`, and left `queued_at` empty although it had handed the notice over."""
    await register(client, "customer", "adas-phone-1")
    await container.notifier.notify_user(CUSTOMER, "Delivered", "Enjoy!", {}, kind=Notice.ORDER)
    await send(container)
    assert google.titles("adas-phone-1") == ["Delivered"]
    [doc] = container.repos.store._collections["notifications"].values()
    doc |= {"queued_at": None, "created_at": utcnow() - timedelta(minutes=40)}
    del doc["ways"]
    assert await container.notifier.send_forgotten() == 0
    await send(container)
    assert google.titles("adas-phone-1") == ["Delivered"]


async def test_old_news_is_not_sent(client, container, google):
    await register(client, "customer", "ada-phone-1")
    await container.notifier.notify_user(
        CUSTOMER, "Too late", "", kind=Notice.PLUS, until=utcnow() - timedelta(seconds=1)
    )
    await send(container)
    assert google.sent == []


async def test_a_deleted_account_gets_nothing(client, container, google):
    await register(client, "customer3", "chika-phone-1")
    uid = PRINCIPALS["customer3"].uid
    await container.notifier.notify_user(uid, "Plus renewed", "Until Sunday", kind=Notice.PLUS)
    assert (await client.delete("/v1/me", headers=auth("customer3"))).status_code == 200
    await send(container)
    assert google.sent == [] and await owner_of(container, "chika-phone-1") is None


async def test_my_data_lists_my_phones(client):
    await register(client, "customer", "ada-phone-1")
    [phone] = (await client.get("/v1/me/export", headers=auth("customer"))).json()["phones"]
    assert (phone["installation_id"], phone["app"], phone["platform"]) == (
        "ada-phone-1",
        "customer",
        "android",
    )


# ================================================================================================ the shops' website
SHOP = "r-jollof-junction"


async def open_shop_site(client, who: str, browser: str, **changes):
    body = {"installation_id": browser, "app": "shop", "platform": "web"} | changes
    return await client.post("/v1/me/devices", json=body, headers=auth(who))


async def test_everybody_in_the_shop_hears_of_a_new_order(flow, client, container, google):
    assert (await open_shop_site(client, "owner", "owners-browser")).status_code == 204
    assert (await open_shop_site(client, "kitchen", "kitchen-tablet")).status_code == 204
    order = await flow.paid_order()
    await send(container)
    told = {phone: message for phone, message in google.sent}
    assert set(told) == {"owners-browser", "kitchen-tablet"}
    message = told["kitchen-tablet"]
    assert message.title == "Payment received" and order["short_code"] in message.body
    assert message.in_browser and message.tag == f"shop-{order['id']}"
    assert message.data["restaurant_id"] == SHOP and message.data["order_id"] == order["id"]
    assert timedelta(0) < message.lifetime <= timedelta(minutes=8)  # no use once the time to answer is over


async def test_everybody_in_the_shop_finds_it_in_their_list(flow, client, container):
    """Without a key for browser notices only the owner's list had any news: managers and the kitchen saw an empty page."""

    async def told(who: str) -> list[str]:
        r = await client.get("/v1/me/notifications", params={"app": "shop"}, headers=auth(who))
        return [n["title"] for n in r.json()]

    await flow.paid_order()
    assert (await told("owner"), await told("kitchen")) == (["Payment received"], [])
    for _ in range(2):  # they open the shops' website
        r = await client.get("/v1/partner/restaurants", headers=auth("kitchen"))
        assert [mine["restaurant"]["id"] for mine in r.json()] == [SHOP]
    await flow.paid_order()
    assert (len(await told("owner")), await told("kitchen")) == (2, ["Payment received"])
    # Somebody who starts there has the news from the first day, and who leaves gets no more of it.
    uid = PRINCIPALS["customer3"].uid
    for shops, news in (({SHOP: "manager"}, 1), ({}, 0)):
        roles = {"roles": ["customer"], "restaurant_roles": shops}
        r = await client.put(f"/v1/admin/users/{uid}/roles", json=roles, headers=auth("admin"))
        assert r.status_code == 200, r.text
        before = len(await told("customer3"))
        await flow.paid_order()
        assert len(await told("customer3")) - before == news


async def test_only_people_of_a_shop_are_told_there(client, container):
    assert (await open_shop_site(client, "customer", "ada-browser")).status_code == 403
    assert (await open_shop_site(client, "owner", "owners-browser", platform="android")).status_code == 422
    assert (await open_shop_site(client, "owner", "owners-browser", app="customer")).status_code == 422


async def test_who_leaves_a_shop_hears_nothing_more_of_it(flow, client, container, google):
    await open_shop_site(client, "kitchen", "kitchen-tablet")
    r = await client.put(
        f"/v1/admin/users/{PRINCIPALS['kitchen'].uid}/roles",
        json={"roles": ["customer"], "restaurant_roles": {}},
        headers=auth("admin"),
    )
    assert r.status_code == 200, r.text
    await flow.paid_order()
    await send(container)
    assert "kitchen-tablet" not in {phone for phone, _ in google.sent}
    assert await owner_of(container, "kitchen-tablet") is None
