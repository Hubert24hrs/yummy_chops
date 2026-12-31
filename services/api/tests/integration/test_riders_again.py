"""Riders, looked at once more (ADR-0040): a suspension stays one, a package that is booked for later is collected at its
time, the watch leaves riders alone who do what we gave them, and its alerts say what is true now."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from test_dispatch_recovery import only_online
from test_rider_kyc import SIGN_UP, send_id_card, set_status, sign_up
from test_riders_place import JOLLOF, PHARMACY, PILLS, two_shops
from test_services_and_parcels import paid_parcel, tomorrow_noon_lagos
from test_trip_fixes import paid_trip
from test_watch_rules import FAR, goes_on, has, stays
from test_waybills import book_and_pay, hub
from test_waybills import quote as waybill_quote
from test_what_stopped import fails_once
from test_who_is_asked import ONE, TWO, choose, online

from conftest import PRINCIPALS, auth, who_is
from gudmeal_api.domain.models import Application


async def solve(client, alert_id: str, note: str = "Called them") -> None:
    r = await client.post(
        f"/v1/admin/alerts/{alert_id}", json={"status": "resolved", "note": note}, headers=auth("support")
    )
    assert r.status_code == 200, r.text


async def give_back(client, order_id: str, rider: str, code: str) -> None:
    r = await client.post(
        f"/v1/rider/deliveries/{order_id}/unassign", json={"reason_code": code}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text


async def report(client, order_id: str, rider: str, kind: str, note: str | None = None) -> None:
    r = await client.post(
        f"/v1/rider/deliveries/{order_id}/report", json={"kind": kind, "note": note}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text


async def out(flow, client) -> tuple[str, str]:
    """An order on its rider's bike."""
    order_id = (await flow.paid_order())["id"]
    await flow.accept(order_id)
    rider = await flow.take(order_id)
    await flow.ready(order_id)
    await flow.collect(order_id, rider)
    return order_id, rider


# ---- a suspension ------------------------------------------------------------------------------------------------


async def test_a_suspension_does_not_end_by_signing_up_again(client, container):
    app = await sign_up(client, container)
    await send_id_card(client)
    decide = "/v1/admin/applications/{}/decision"
    r = await client.post(decide.format(app["id"]), json={"approve": True}, headers=auth("admin"))
    assert r.status_code == 200, r.text
    assert (await set_status(client, "cust-2", "suspended")).status_code == 204
    r = await client.post("/v1/applications/rider", json=SIGN_UP, headers=auth("customer2"))
    assert r.status_code == 409 and "contact our support team" in r.json()["error"]["message"]
    # One that came in before is turned down. That says nothing about their ID card, and they are still suspended...
    now = datetime.now(UTC)
    await container.repos.applications.create(
        Application(id="old", type="rider", applicant_uid="cust-2", data=SIGN_UP, submitted_at=now)
    )
    r = await client.post(
        decide.format("old"), json={"approve": False, "reason": "Suspended"}, headers=auth("admin")
    )
    assert r.status_code == 200, r.text
    assert (await container.repos.riders.get("cust-2")).status == "suspended"
    assert (await container.repos.rider_kyc.get("cust-2")).status == "verified"
    # ... until the team ends it.
    assert (await set_status(client, "cust-2", "active")).status_code == 204
    assert (await container.repos.riders.get("cust-2")).status == "active"


async def test_the_end_of_a_suspension_is_no_check_of_the_id_card(client, container):
    await sign_up(client, container)
    assert (await set_status(client, "cust-2", "suspended")).status_code == 204
    assert (await set_status(client, "cust-2", "active")).status_code == 204
    assert (await container.repos.riders.get("cust-2")).status == "pending"
    r = await client.put("/v1/rider/availability", json={"online": True}, headers=auth("new_rider"))
    assert r.status_code == 403 and "ID card" in r.json()["error"]["message"]
    await send_id_card(client)
    r = await client.post(
        "/v1/admin/rider-kyc/cust-2/decision", json={"approve": True}, headers=auth("admin")
    )
    assert r.status_code == 200, r.text
    assert (await container.repos.riders.get("cust-2")).status == "active"


async def test_a_suspended_rider_hears_that_it_is_not_about_their_id_card(client):
    assert (await set_status(client, ONE, "suspended")).status_code == 204
    r = await client.put("/v1/rider/availability", json={"online": True}, headers=auth("rider1"))
    assert r.status_code == 403
    assert "ID card" not in r.json()["error"]["message"] and "contact support" in r.json()["error"]["message"]


async def test_a_suspension_that_stopped_half_way_is_finished(flow, client, container, monkeypatch):
    order_id = (await flow.paid_order())["id"]
    await flow.accept(order_id)
    rider = await flow.take(order_id)
    uid = PRINCIPALS[rider].uid
    fails_once(monkeypatch, container.dispatch, "stop_rider")
    with pytest.raises(ConnectionError):
        await set_status(client, uid, "suspended")
    assert (await container.repos.riders.get(uid)).status == "suspended" and await has(
        flow, order_id
    ) == rider
    log = (await client.get("/v1/admin/audit?limit=20", headers=auth("admin"))).json()
    assert "rider.status_changed" in [row["action"] for row in log]  # the log knows who did it
    await flow.sweep()
    assert await has(flow, order_id) is None
    offer = await flow.offer(order_id)
    assert offer is not None and offer.rider_id != uid


async def test_who_waits_for_the_check_of_their_id_card_keeps_no_order(flow, client, container, monkeypatch):
    """The same twice: also the end of the suspension stopped half-way. The version before this one suspended the rider and
    did not write down what they were. Nobody has seen their ID card, so they are not active after it, and the order must
    not stay with them."""
    order_id = (await flow.paid_order())["id"]
    await flow.accept(order_id)
    rider = await flow.take(order_id)
    uid = PRINCIPALS[rider].uid
    r = await client.get(
        "/v1/rider/kyc", headers=auth(rider)
    )  # the app asked once: there is an empty record now
    assert r.status_code == 200, r.text
    for status in ("suspended", "active"):
        fails_once(monkeypatch, container.dispatch, "stop_rider")
        with pytest.raises(ConnectionError):
            await set_status(client, uid, status)
        await container.repos.riders.update(uid, {"suspended_from": None})
    assert (await container.repos.riders.get(uid)).status == "pending"
    assert await has(flow, order_id) == rider
    await flow.sweep()
    assert await has(flow, order_id) is None
    assert (await container.repos.riders.get(uid)).active_order_ids == []


async def test_what_a_suspended_rider_still_has_is_news_once(flow, client, container, monkeypatch):
    order_id, rider = await out(flow, client)
    fails_once(monkeypatch, container.watch, "rider_stopped")
    with pytest.raises(ConnectionError):
        await set_status(client, PRINCIPALS[rider].uid, "suspended")
    assert "rider_suspended" not in await flow.alerts()
    await flow.sweep()
    alert = (await flow.alerts())["rider_suspended"]
    assert alert["order_id"] == order_id and alert["priority"] == "high"
    await solve(client, alert["id"], "They bring it now")
    await flow.sweep()
    assert "rider_suspended" not in await flow.alerts()
    assert await has(flow, order_id) == rider


# ---- a package that is booked for later --------------------------------------------------------------------------


async def test_a_package_for_later_is_collected_at_its_time(flow, client, container):
    """A rider is called half an hour before. They are told when the sender wants it to be collected, the customer hears
    the right time, and nobody asks the rider where they are before that."""
    await flow.limits(riders={"call_lead_minutes": 15})
    booked = tomorrow_noon_lagos()
    order_id = (await paid_parcel(client, scheduled_for=booked.isoformat()))["id"]
    early = booked - timedelta(minutes=30) - datetime.now(UTC)
    await flow.later(order_id, seconds=early.total_seconds())  # it is half past eleven on that day
    await container.orders.release_parcel({"order_id": order_id})
    offer = await flow.offer(order_id)
    assert offer is not None
    due = (await flow.doc(order_id)).scheduled_for
    assert " at " in offer.job and offer.job.startswith("Package pickup in Lekki Phase 1")
    rider = await flow.take(order_id)
    seen = (await client.get("/v1/rider/deliveries", headers=auth(rider))).json()
    assert datetime.fromisoformat(seen[0]["scheduled_for"]) == due
    arrives = (await flow.doc(order_id)).estimated_delivery_at
    assert timedelta(minutes=5) < arrives - due < timedelta(hours=2)
    # Four minutes to noon, and six minutes after it: nobody has to be there yet, or is late.
    for minutes in (26, 10):
        assert "rider_not_at_shop" not in await goes_on(flow, [order_id], rider, minutes=minutes)
    assert "Are you on the way?" not in flow.told(rider) and await has(flow, order_id) == rider
    assert "rider_not_at_shop" in await goes_on(flow, [order_id], rider, minutes=10)
    assert flow.told(rider)[-1] == "Are you on the way?" and await has(flow, order_id) == rider


async def test_a_package_for_now_names_no_time(flow, client):
    order_id = (await paid_parcel(client))["id"]
    offer = await flow.offer(order_id)
    assert offer is not None and offer.job == "Package pickup in Lekki Phase 1"


# ---- whom the watch leaves alone ---------------------------------------------------------------------------------


async def test_who_brings_something_else_that_we_gave_them_keeps_the_next_one(flow, client, container):
    """The team chose them for a second order while the first one was on their bike."""
    await online(container, ONE)
    await flow.limits(riders={"call_lead_minutes": 15})
    first, rider = await out(flow, client)
    second = (await flow.paid_order("customer2", restaurant_id=PHARMACY, lines=PILLS))["id"]
    await flow.accept(second, shop=PHARMACY, who="ops")
    await flow.ready(second, shop=PHARMACY, who="ops")
    assert (await choose(client, second, ONE, override=True)).status_code == 200
    await goes_on(flow, [first, second], rider, minutes=26)
    alerts = await goes_on(flow, [first, second], rider, minutes=10)
    assert "rider_not_at_shop" in alerts  # the team can see it, and decides
    assert await has(flow, second) == rider


async def test_who_waits_at_another_shop_keeps_the_next_one(flow, client, container):
    """Two orders from next door that we put together: the first kitchen is late."""
    near = {"lat": JOLLOF["lat"] + 0.0063, "lng": JOLLOF["lng"]}  # 700 metres
    await container.repos.restaurants.update(PHARMACY, {"location": near})
    await online(container, ONE)
    await flow.limits(riders={"call_lead_minutes": 15})
    meal = (await flow.paid_order())["id"]
    await flow.accept(meal, minutes=15)
    rider = await flow.take(meal)
    pills = (await flow.paid_order("customer2", restaurant_id=PHARMACY, lines=PILLS))["id"]
    await flow.accept(pills, minutes=15, shop=PHARMACY, who="ops")
    assert await flow.take(pills) == rider
    r = await client.post(f"/v1/rider/deliveries/{meal}/arrived", json={"where": "shop"}, headers=auth(rider))
    assert r.status_code == 200, r.text
    for order_id in (meal, pills):
        await flow.later(order_id, minutes=15)
    await flow.ready(pills, shop=PHARMACY, who="ops")
    for minutes in (11, 10):
        await goes_on(flow, [meal, pills], rider, minutes=minutes, place=JOLLOF)
    assert [await has(flow, i) for i in (meal, pills)] == [rider, rider]


async def test_who_waits_at_one_shop_of_a_trip_is_not_asked_about_the_next(flow, client):
    await flow.limits(riders={"call_lead_minutes": 15})
    ids = list(await two_shops(flow, client))
    rider = await flow.take(ids[0])
    r = await client.post(
        f"/v1/rider/deliveries/{ids[0]}/arrived", json={"where": "shop"}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text
    await flow.ready(ids[1], shop=PHARMACY, who="ops")
    for minutes in (26, 10, 10):
        alerts = await goes_on(flow, ids, rider, minutes=minutes, place=JOLLOF)
        assert "rider_not_at_shop" not in alerts and "prep_late" in alerts  # it is the kitchen that is late
    assert [await has(flow, i) for i in ids] == [rider, rider]
    assert "Are you on the way?" not in flow.told(rider)


async def test_who_was_just_taken_off_is_not_asked_any_more(flow, client, container):
    await flow.limits(riders={"call_lead_minutes": 15})
    ids = list(await two_shops(flow, client))
    rider = await flow.take(ids[0])
    await flow.ready(ids[0])
    for order_id in ids:
        await flow.later(order_id, minutes=36)
    await flow.ready(ids[1], shop=PHARMACY, who="ops")  # had more time: its own clock began later
    await container.repos.orders.update(ids[1], {"ready_at": datetime.now(UTC) - timedelta(minutes=11)})
    await stays(container, rider, FAR)
    await flow.sweep()
    assert rider not in [await has(flow, i) for i in ids]
    told = flow.told(rider)
    assert "Are you on the way?" not in told[told.index("Delivery given to another rider") :]


# ---- what an alert says ------------------------------------------------------------------------------------------


async def test_a_solved_alert_does_not_hide_the_second_order_of_a_trip(flow, client, container):
    """Two riders bring the two orders of one cart, and both are late: one alert for the trip."""
    ids = list(await two_shops(flow, client))
    first = await flow.take(ids[0])
    await flow.ready(ids[0])
    await flow.collect(ids[0], first)
    await give_back(client, ids[1], first, "shop_closed")
    second = await flow.take(ids[1])
    await flow.ready(ids[1], shop=PHARMACY, who="ops")
    await flow.collect(ids[1], second)
    promised = (await flow.doc(ids[0])).promised_delivery_at
    late = (promised - datetime.now(UTC)).total_seconds() / 60 + 20

    async def time_passes(minutes: float) -> dict:
        for order_id in ids:
            await flow.later(order_id, minutes=minutes)
        for who in (first, second):
            await stays(container, who, FAR)
        await flow.sweep()
        return await flow.alerts()

    alert = (await time_passes(late))["delivery_late"]
    assert alert["order_id"] == ids[0]
    await solve(client, alert["id"], "The rider is at the door")
    assert "delivery_late" not in await time_passes(5)
    code = (await flow.codes(ids[0]))["delivery_code"]
    r = await client.post(f"/v1/rider/deliveries/{ids[0]}/deliver", json={"code": code}, headers=auth(first))
    assert r.status_code == 200, r.text
    alert = (await time_passes(30))["delivery_late"]
    assert (alert["order_id"], alert["rider"]["id"]) == (ids[1], PRINCIPALS[second].uid)
    await solve(client, alert["id"])  # for this one, too
    assert "delivery_late" not in await time_passes(25)


async def test_an_alert_names_the_rider_who_has_the_order_now(flow, client, container):
    order_id = (await flow.paid_order())["id"]
    await flow.accept(order_id)
    first = await flow.take(order_id)
    await flow.ready(order_id)
    promised = (await flow.doc(order_id)).promised_delivery_at
    late = (promised - datetime.now(UTC)).total_seconds() / 60 + 16
    alert = (await goes_on(flow, [order_id], first, minutes=late))["delivery_late"]
    assert alert["rider"]["id"] == PRINCIPALS[first].uid
    second = TWO if PRINCIPALS[first].uid == ONE else ONE
    assert (await choose(client, order_id, second, override=True)).status_code == 200
    await flow.collect(order_id, who_is(second))
    alert = (await goes_on(flow, [order_id], who_is(second), minutes=20))["delivery_late"]
    assert (alert["rider"]["id"], alert["priority"]) == (second, "urgent")


async def test_what_riders_wrote_before_is_kept(flow, client, container):
    order_id = (await flow.paid_order())["id"]
    await flow.accept(order_id)
    first = await flow.take(order_id)
    await report(client, order_id, first, "shop_not_ready", "They have not started")
    since = (await container.repos.tickets.get(f"watch-rider_report-{order_id}-shop_not_ready")).facts[
        "since"
    ]
    await report(client, order_id, first, "shop_not_ready")  # the same again, with nothing to add
    alert = (await flow.alerts())["rider_report"]
    assert "They have not started" in alert["text"] and not alert["notes"]
    # Another rider comes, and says the same with other words.
    await give_back(client, order_id, first, "shop_too_slow")
    second = await flow.take(order_id)
    await report(client, order_id, second, "shop_not_ready", "The gate is closed")
    alert = (await flow.alerts())["rider_report"]
    assert "The gate is closed" in alert["text"] and alert["rider"]["id"] == PRINCIPALS[second].uid
    [before] = alert["notes"]
    assert "They have not started" in before["text"]
    # The shop has been a problem since the first time.
    kept = await container.repos.tickets.get(alert["id"])
    assert kept.facts["since"] == since
    # Collected: it is over, and nobody has to close it.
    await flow.ready(order_id)
    await flow.collect(order_id, second)
    await flow.sweep()
    assert "rider_report" not in await flow.alerts()
    kept = await container.repos.tickets.get(alert["id"])
    assert kept.status == "resolved" and "has the order now" in (kept.resolution or "")


async def test_what_a_rider_wrote_at_the_door_is_not_over_yet(flow, client):
    order_id, rider = await out(flow, client)
    await report(client, order_id, rider, "wrong_address", "There is no house 14")
    await flow.later(order_id, minutes=15)
    await report(client, order_id, rider, "wrong_address")
    await flow.sweep()
    assert "There is no house 14" in (await flow.alerts())["rider_report"]["text"]


async def test_a_rider_who_waits_for_our_call_is_not_forgotten(flow, client, container):
    """They collected an order that we had given to somebody else, who then brings it (or says so)."""
    order_id = (await flow.paid_order())["id"]
    await flow.accept(order_id)
    first = await flow.take(order_id)
    second = TWO if PRINCIPALS[first].uid == ONE else ONE
    assert (await choose(client, order_id, second, override=True)).status_code == 200
    await flow.ready(order_id)
    r = await client.post(f"/v1/rider/deliveries/{order_id}/pickup", headers=auth(first))
    assert r.status_code in (403, 409) and "our team will call you" in r.json()["error"]["message"], r.text
    await flow.collect(order_id, who_is(second))
    code = (await flow.codes(order_id))["delivery_code"]
    r = await client.post(
        f"/v1/rider/deliveries/{order_id}/deliver", json={"code": code}, headers=auth(who_is(second))
    )
    assert r.status_code == 200, r.text
    await flow.sweep()
    alert = (await flow.alerts())["rider_report"]
    assert alert["rider"]["id"] == PRINCIPALS[first].uid


async def test_a_waybill_that_is_stuck_again_is_news_again(flow, client, container):
    order = await book_and_pay(client, await waybill_quote(client, first_mile="dropoff"))
    order_id, code = order["id"], order["waybill"]["tracking_code"]
    alert_id = f"watch-waybill_late-{order_id}"

    async def days_pass(days: float) -> str:
        """Everything that is written down happened, or was promised for, that much earlier. Then the watch looks."""
        waybill = (await flow.doc(order_id)).waybill
        moves = [m.model_copy(update={"at": m.at - timedelta(days=days)}) for m in waybill.milestones]
        whole = timedelta(days=round(days))
        waybill = waybill.model_copy(update={"eta_to": waybill.eta_to - whole, "milestones": moves})
        await container.repos.orders.update(order_id, {"waybill": waybill.model_dump(mode="json")})
        await flow.later(order_id, days=days)
        await flow.sweep()
        alert = await container.repos.tickets.get(alert_id)
        return alert.status if alert else "none"

    promised = (await flow.doc(order_id)).waybill.eta_to
    assert await days_pass((promised - datetime.now(UTC).date()).days + 2) == "open"
    await solve(client, alert_id, "They bring it today")
    assert await days_pass(0) == "resolved"  # at the same place that is no news
    assert await days_pass(1) == "open"  # they did not
    await solve(client, alert_id, "They bring it now")
    # It is brought and sent on, and then nobody hears of it any more.
    here = {"hub_id": order["waybill"]["origin_hub_id"]}
    await hub(client, "receive", {**here, "tracking_code": code})
    await hub(client, "depart", {**here, "tracking_codes": [code], "trip_reference": "LAG-ENU-9"})
    await flow.sweep()
    assert (await container.repos.tickets.get(alert_id)).status == "resolved"  # it has just moved
    assert await days_pass(2) == "open"
    assert "has not reached" in (await container.repos.tickets.get(alert_id)).description
    await solve(client, alert_id, "The carrier looks for it")
    assert await days_pass(0) == "resolved"
    assert await days_pass(3) == "open"  # nobody has written anything for days, and it is nowhere


async def test_a_look_does_not_end_what_was_raised_meanwhile(flow, container, monkeypatch):
    """The timer of an order came while the watch was reading all the others."""
    order_id = (await flow.paid_order())["id"]
    await only_online(container)
    await flow.accept(order_id)
    minutes = (await container.limits.get()).riders.no_rider_minutes
    due = datetime.now(UTC) + timedelta(seconds=0.5)
    await container.repos.orders.update(order_id, {"search_since": due - timedelta(minutes=minutes)})
    watch, read = container.watch, container.watch._open_alerts

    async def slowly():
        await asyncio.sleep(0.7)
        await watch.check({"order_id": order_id})
        return await read()

    monkeypatch.setattr(watch, "_open_alerts", slowly)
    await watch.run()
    monkeypatch.undo()
    assert "no_rider" in await flow.alerts()


# ---- who is asked, and what counts -------------------------------------------------------------------------------


async def test_one_more_shop_of_a_trip_has_to_go_with_the_rest(flow, client, container):
    """While the second shop had not answered, the rider got something else from next door to the first one."""
    await online(container, ONE)
    meal, pills = await paid_trip(flow, client)
    await flow.accept(meal["id"])
    rider = await flow.take(meal["id"])
    other = (await flow.paid_order("customer2"))["id"]
    await flow.accept(other)
    assert await flow.take(other) == rider
    await flow.accept(
        pills["id"], minutes=60, shop=PHARMACY, who="ops"
    )  # ready much later than the other two
    assert await has(flow, pills["id"]) is None
    assert set((await container.repos.riders.get(ONE)).active_order_ids) == {meal["id"], other}


async def test_who_gave_a_trip_back_is_not_asked_for_the_rest_of_it(flow, client, container):
    meal, pills = await paid_trip(flow, client)
    await only_online(container, ONE)
    await flow.accept(meal["id"])
    rider = await flow.take(meal["id"])
    await give_back(client, meal["id"], rider, "bike_problem")
    await flow.accept(pills["id"], shop=PHARMACY, who="ops")
    assert await flow.offer(pills["id"]) is None
    # The team may choose them all the same: then they get the other shop as well, as everybody would.
    assert (await choose(client, meal["id"], ONE, override=True)).status_code == 200
    await container.dispatch.start(pills["id"])
    assert [await has(flow, i["id"]) for i in (meal, pills)] == [rider, rider]


async def test_a_closed_shop_does_not_end_the_trip_for_its_rider(flow, client, container):
    meal, pills = await paid_trip(flow, client)
    await only_online(container, ONE)
    await flow.accept(meal["id"])
    rider = await flow.take(meal["id"])
    await give_back(client, meal["id"], rider, "shop_closed")
    await flow.accept(pills["id"], shop=PHARMACY, who="ops")
    offer = await flow.offer(pills["id"])
    assert offer is not None and offer.rider_id == ONE


async def test_questions_that_we_took_back_do_not_count(flow, client, container):
    await online(container, ONE)
    start = {"offers_received": 3, "offers_accepted": 3, "acceptance_rate": 1.0}
    await container.repos.riders.update(ONE, start)
    for _ in range(2):
        order_id = (await flow.paid_order())["id"]
        await flow.accept(order_id)
        assert (await flow.offer(order_id)).rider_id == ONE
        assert (await choose(client, order_id, TWO, override=True)).status_code == 200  # the team was faster
        await container.repos.riders.update(TWO, {"active_order_ids": []})
    await flow.deliver((await flow.paid_order())["id"])
    rider = await container.repos.riders.get(ONE)
    assert (rider.offers_received, rider.offers_accepted, rider.acceptance_rate) == (4, 4, 1.0)


async def test_a_closed_shop_is_not_the_riders_fault(flow, client, container):
    drops = (await container.limits.get()).riders.dropped_jobs_per_week
    for code in ("shop_closed", "shop_too_slow", "bike_problem"):
        for n in range(drops):
            await only_online(container, ONE)
            order_id = (await flow.paid_order())["id"]
            await flow.accept(order_id)
            await give_back(client, order_id, await flow.take(order_id), code)
            theirs = code == "bike_problem" and n == drops - 1
            assert ("rider_drops" in await flow.alerts()) is theirs


# ---- where they are ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("still_online", [False, True])
async def test_a_position_that_arrives_as_the_delivery_ends(
    flow, client, container, monkeypatch, still_online
):
    """The customer's door is not kept: of an online rider we know the part of the city, of the others nothing."""
    order_id, rider = await out(flow, client)
    uid = PRINCIPALS[rider].uid
    r = await client.put("/v1/rider/availability", json={"online": still_online}, headers=auth(rider))
    assert r.status_code == 200, r.text
    code = (await flow.codes(order_id))["delivery_code"]
    read = container.dispatch._active_deliveries

    async def as_it_ends(profile):
        found = await read(profile)
        monkeypatch.undo()
        r = await client.post(
            f"/v1/rider/deliveries/{order_id}/deliver", json={"code": code}, headers=auth(rider)
        )
        assert r.status_code == 200, r.text
        return found

    monkeypatch.setattr(container.dispatch, "_active_deliveries", as_it_ends)
    door = {"lat": 6.43215, "lng": 3.41234}
    r = await client.post("/v1/rider/location", json=door, headers=auth(rider))
    assert r.status_code == 204, r.text
    kept = (await container.repos.riders.get(uid)).last_location
    if still_online:
        assert kept is not None and (kept.lat, kept.lng) != (door["lat"], door["lng"])
    else:
        assert kept is None
    shown = await container.repos.store.get(container.repos.tracking_path(order_id)) or {}
    assert not shown.get("active") and shown.get("rider_location") is None
