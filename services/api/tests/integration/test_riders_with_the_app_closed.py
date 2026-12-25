"""Jobs reach riders who are online with the app closed: by a notice on their phone, after everybody whose app is
running, and only once until the app is heard from again (ADR-0037)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from test_dispatch_recovery import PICKUP, offered_to, only_online, paid_parcel

from conftest import PRINCIPALS, auth
from gudmeal_api.services import dispatch as dispatch_mod
from gudmeal_api.services.dispatch import ASLEEP_FOR
from gudmeal_api.services.notices import TASK_SEND_NOTICE, PushOutcome, PushResult, utcnow

RIDER1, RIDER2 = PRINCIPALS["rider1"].uid, PRINCIPALS["rider2"].uid


class FakeGoogle:
    def __init__(self) -> None:
        self.sent = []

    async def send(self, message, installation_ids):
        self.sent += [(phone, message) for phone in installation_ids]
        return [PushResult(PushOutcome.SENT)] * len(installation_ids)


@pytest.fixture
def google(container) -> FakeGoogle:
    container.notifier.sender = FakeGoogle()
    return container.notifier.sender


async def has_phone(client, who: str) -> None:
    r = await client.post(
        "/v1/me/devices",
        json={"installation_id": f"phone-of-{who}", "app": "rider", "platform": "android"},
        headers=auth(who),
    )
    assert r.status_code == 204, r.text


async def last_heard(container, uid: str, ago: timedelta) -> None:
    await container.repos.riders.update(uid, {"last_location_at": utcnow() - ago})


async def offer_runs_out(container, order_id: str) -> None:
    [offer] = await container.repos.assignments.find(
        where=[("order_id", "==", order_id), ("status", "==", "offered")]
    )
    await its_time_is_up(container, offer.id)
    await container.dispatch.handle_offer_timeout({"assignment_id": offer.id})


async def its_time_is_up(container, offer_id: str) -> None:
    ended = utcnow() - timedelta(seconds=10)
    times = {"offered_at": ended - timedelta(seconds=45), "expires_at": ended}
    await container.repos.assignments.update(offer_id, times)


async def test_a_closed_app_is_told_by_a_notice(client, container, google):
    await only_online(container, RIDER1)
    await has_phone(client, "rider1")
    await last_heard(container, RIDER1, timedelta(minutes=20))
    order_id = await paid_parcel(client)
    assert await offered_to(client, "rider1") == [order_id]

    await container.tasks.run_all(TASK_SEND_NOTICE)
    [(phone, message)] = [s for s in google.sent if s[1].data["kind"] == "job_offer"]
    assert phone == "phone-of-rider1" and message.channel == "jobs_v1" and message.urgent
    assert "from where you last were" in message.body  # not "away": the distance is from an old position
    # The notice dies with the offer: a phone without a connection does not ring for a job that is gone.
    assert timedelta(0) < message.lifetime <= timedelta(seconds=container.dispatch.offer_timeout)
    [offer] = await container.repos.assignments.find(where=[("order_id", "==", order_id)])
    assert message.data["assignment_id"] == offer.id

    # They open the app from the notice and take it.
    r = await client.post(f"/v1/rider/offers/{offer.id}/accept", headers=auth("rider1"))
    assert r.status_code == 200, r.text


async def test_without_a_phone_to_tell_nobody_is_asked(client, container, google):
    await only_online(container, RIDER1)
    await last_heard(container, RIDER1, timedelta(minutes=20))
    order_id = await paid_parcel(client)
    assert await offered_to(client, "rider1") == []
    # The phone's other app (as a customer) does not count: riders' notices do not go there.
    r = await client.post(
        "/v1/me/devices",
        json={"installation_id": "phone-of-rider1", "app": "customer", "platform": "android"},
        headers=auth("rider1"),
    )
    assert r.status_code == 204
    await container.dispatch.retry({"order_id": order_id})
    assert await offered_to(client, "rider1") == []


async def test_without_notices_dispatch_is_as_before(client, container):
    """Local servers cannot send notices, so a closed app there is not asked."""
    await only_online(container, RIDER1)
    await has_phone(client, "rider1")
    await last_heard(container, RIDER1, timedelta(minutes=20))
    await paid_parcel(client)
    assert await offered_to(client, "rider1") == []


async def test_riders_with_the_app_running_go_first(client, container, google):
    await only_online(container, RIDER1, RIDER2)
    await has_phone(client, "rider1")
    here = (await container.repos.riders.get(RIDER1)).last_location
    far = here.model_copy(update={"lat": here.lat + 0.02})
    await container.repos.riders.update(RIDER2, {"last_location": far.model_dump()})
    await last_heard(container, RIDER1, timedelta(minutes=20))
    await last_heard(container, RIDER2, timedelta(seconds=10))
    order_id = await paid_parcel(client)
    assert await offered_to(client, "rider2") == [order_id] and await offered_to(client, "rider1") == []
    # Nobody else is running the app: now the sleeping one is asked.
    await offer_runs_out(container, order_id)
    assert await offered_to(client, "rider1") == [order_id]


async def test_the_app_running_further_away_still_goes_first(client, container, google):
    """The search widens round by round, so the first one does not reach them yet: nobody else is asked meanwhile."""
    await only_online(container, RIDER1, RIDER2)
    await has_phone(client, "rider1")
    pickup = PICKUP["location"]
    far = {**pickup, "lat": pickup["lat"] + 0.072}  # 8 km; the first round looks 6 km around, the second 9 km
    await container.repos.riders.update(RIDER2, {"last_location": far})
    await last_heard(container, RIDER1, timedelta(minutes=20))
    await last_heard(container, RIDER2, timedelta(seconds=10))
    order_id = await paid_parcel(client)
    assert await offered_to(client, "rider1") == [] and await offered_to(client, "rider2") == []
    await container.dispatch.retry({"order_id": order_id})
    assert await offered_to(client, "rider2") == [order_id] and await offered_to(client, "rider1") == []


async def test_no_answer_means_no_more_offers_until_the_app_is_back(client, container, google, monkeypatch):
    monkeypatch.setattr(container.dispatch, "reoffer_after", timedelta(0))
    await only_online(container, RIDER1)
    await has_phone(client, "rider1")
    await last_heard(container, RIDER1, timedelta(minutes=20))
    order_id = await paid_parcel(client)
    await offer_runs_out(container, order_id)
    assert await offered_to(client, "rider1") == []
    await container.dispatch.retry({"order_id": order_id})
    assert await offered_to(client, "rider1") == []

    # The app is opened again and sends its position: jobs come as usual, and closing it once more asks once more.
    where = (await container.repos.riders.get(RIDER1)).last_location
    r = await client.post("/v1/rider/location", json=where.model_dump(), headers=auth("rider1"))
    assert r.status_code in (200, 204), r.text
    assert await offered_to(client, "rider1") == [order_id]


@pytest.mark.parametrize(
    ("last_seen", "counts"),
    [
        (timedelta(minutes=20), 0),
        (timedelta(seconds=30), 1),  # they had the app open again, and left the offer unanswered
    ],
)
async def test_only_an_offer_they_could_see_lowers_the_acceptance_rate(
    client, container, google, last_seen, counts
):
    await only_online(container, RIDER1)
    await has_phone(client, "rider1")
    await last_heard(container, RIDER1, timedelta(minutes=20))
    before = (await container.repos.riders.get(RIDER1)).offers_received
    order_id = await paid_parcel(client)
    await last_heard(container, RIDER1, last_seen)
    await offer_runs_out(container, order_id)
    assert (await container.repos.riders.get(RIDER1)).offers_received == before + counts


async def test_opening_the_app_just_after_the_offer_ran_out_brings_the_job(client, container, google):
    """They picked the phone up a moment too late. Nobody else is there, so the job must not wait five minutes."""
    await only_online(container, RIDER1)
    await has_phone(client, "rider1")
    await last_heard(container, RIDER1, timedelta(minutes=20))
    order_id = await paid_parcel(client)
    await offer_runs_out(container, order_id)
    assert await offered_to(client, "rider1") == []
    where = (await container.repos.riders.get(RIDER1)).last_location
    r = await client.post("/v1/rider/location", json=where.model_dump(), headers=auth("rider1"))
    assert r.status_code == 204, r.text
    assert await offered_to(client, "rider1") == [order_id]


async def test_opening_the_app_before_the_offers_timer_ran_brings_the_job_too(client, container, google):
    """The offer was gone a moment earlier, only its timer had not run yet: they could not see it."""
    await only_online(container, RIDER1)
    await has_phone(client, "rider1")
    await last_heard(container, RIDER1, timedelta(minutes=20))
    before = (await container.repos.riders.get(RIDER1)).offers_received
    order_id = await paid_parcel(client)
    [offer] = await container.repos.assignments.find(where=[("order_id", "==", order_id)])
    await its_time_is_up(container, offer.id)
    where = (await container.repos.riders.get(RIDER1)).last_location
    await client.post("/v1/rider/location", json=where.model_dump(), headers=auth("rider1"))
    await container.dispatch.handle_offer_timeout({"assignment_id": offer.id})
    assert await offered_to(client, "rider1") == [order_id]
    assert (await container.repos.riders.get(RIDER1)).offers_received == before + 1  # only the new offer


async def test_a_new_riders_first_offer_missed_with_the_app_closed_costs_nothing(client, container, google):
    await only_online(container, RIDER1)
    await has_phone(client, "rider1")
    await last_heard(container, RIDER1, timedelta(minutes=20))
    new = {"offers_received": 0, "offers_accepted": 0, "acceptance_rate": 1.0}
    await container.repos.riders.update(RIDER1, new)
    await offer_runs_out(container, await paid_parcel(client))
    rider = await container.repos.riders.get(RIDER1)
    assert (rider.offers_received, rider.acceptance_rate) == (0, 1.0)


async def test_two_offers_missed_with_the_app_closed_count_for_nothing(client, container, google):
    await only_online(container, RIDER1)
    await has_phone(client, "rider1")
    await last_heard(container, RIDER1, timedelta(minutes=20))
    before = await container.repos.riders.get(RIDER1)
    orders = [await paid_parcel(client), await paid_parcel(client)]
    assert sorted(await offered_to(client, "rider1")) == sorted(orders)
    for order_id in orders:
        await offer_runs_out(container, order_id)
    after = await container.repos.riders.get(RIDER1)
    assert (after.offers_received, after.acceptance_rate) == (before.offers_received, before.acceptance_rate)


async def test_a_rider_not_heard_from_for_long_is_left_alone(client, container, google):
    await only_online(container, RIDER1)
    await has_phone(client, "rider1")
    await last_heard(container, RIDER1, ASLEEP_FOR + timedelta(minutes=1))
    await paid_parcel(client)
    assert await offered_to(client, "rider1") == []


async def test_offline_means_offline(client, container, google):
    await only_online(container)
    await has_phone(client, "rider1")
    await last_heard(container, RIDER1, timedelta(minutes=20))
    await paid_parcel(client)
    assert await offered_to(client, "rider1") == []


async def test_an_answered_offer_is_not_announced(client, container, google):
    """The rider had the app open and took the job before the notice was sent."""
    await only_online(container, RIDER1)
    await has_phone(client, "rider1")
    await last_heard(container, RIDER1, timedelta(seconds=5))
    order_id = await paid_parcel(client)
    [offer] = await container.repos.assignments.find(where=[("order_id", "==", order_id)])
    assert (
        await client.post(f"/v1/rider/offers/{offer.id}/accept", headers=auth("rider1"))
    ).status_code == 200
    await container.tasks.run_all(TASK_SEND_NOTICE)
    assert [m for _, m in google.sent if m.data["kind"] == "job_offer"] == []


async def test_cash_limits_hold_for_sleeping_riders_too(client, container, google, monkeypatch):
    async def full_pockets(rider, cash_due):
        return False

    monkeypatch.setattr(container.dispatch, "_can_carry", full_pockets)
    monkeypatch.setattr(dispatch_mod.Order, "cash_to_collect_kobo", property(lambda self: 100), raising=False)
    await only_online(container, RIDER1)
    await has_phone(client, "rider1")
    await last_heard(container, RIDER1, timedelta(minutes=20))
    await paid_parcel(client)
    assert await offered_to(client, "rider1") == []
