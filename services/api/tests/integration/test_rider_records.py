"""How riders are doing, and the photo at the door (ADR-0043)."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta

from conftest import auth, who_is

JPEG = b"\xff\xd8\xff" + b"a photo of a door" * 20
DAILY = {"url": "/internal/jobs/daily-check", "headers": {"X-Internal-Token": "test-internal-secret"}}


def as_upload(data: bytes = JPEG) -> dict[str, str]:
    return {"data": base64.b64encode(data).decode()}


async def record(client, who: str, **params) -> dict:
    r = await client.get("/v1/rider/record", params=params, headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def delivered(flow) -> tuple[dict, str]:
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    return order, who_is((await flow.doc(order["id"])).rider_id)


async def test_a_rider_sees_how_they_did(flow, client):
    order, rider = await delivered(flow)
    r = await client.post(
        f"/v1/orders/{order['id']}/review",
        json={"food_rating": 5, "delivery_rating": 4},
        headers=auth("customer"),
    )
    assert r.status_code == 201, r.text
    seen = await record(client, rider)
    assert (seen["days"], seen["offers"], seen["accepted"], seen["delivered"]) == (30, 1, 1, 1)
    assert seen["acceptance_rate"] == 1 and seen["on_time_rate"] == 1
    assert seen["rating_count"] > 0 and seen["complaints"] == 0
    assert "jobs" not in seen
    assert (await client.get("/v1/rider/record?days=0", headers=auth(rider))).status_code == 422
    assert (await client.get("/v1/rider/record", headers=auth("customer"))).status_code == 403


async def test_the_team_sees_the_jobs_behind_it(flow, client):
    order = await flow.paid_order()
    await flow.accept(order["id"])
    offer = await flow.offer(order["id"])
    who = who_is(offer.rider_id)
    r = await client.post(
        f"/v1/rider/offers/{offer.id}/decline",
        json={"reason_code": "too_far", "reason": "I am in Ajah"},
        headers=auth(who),
    )
    assert r.status_code == 204, r.text
    r = await client.get(f"/v1/admin/riders/{offer.rider_id}/record", headers=auth("ops"))
    assert r.status_code == 200, r.text
    found = r.json()
    assert found["declined"] == 1 and found["reasons"] == [{"text": "Too far away", "count": 1}]
    [job] = found["jobs"]
    assert (job["code"], job["status"]) == (order["short_code"], "declined")
    assert job["reason"] == "Too far away: I am in Ajah"
    assert "score" not in job
    for other in ("customer", who, "support"):
        r = await client.get(f"/v1/admin/riders/{offer.rider_id}/record", headers=auth(other))
        assert r.status_code == 403, other
    assert (await client.get("/v1/admin/riders/nobody/record", headers=auth("ops"))).status_code == 404


async def test_a_complaint_about_the_rider_is_counted(flow, client):
    order, rider = await delivered(flow)
    for category in ("rider", "missing_item"):
        r = await client.post(
            "/v1/support/tickets",
            json={"category": category, "description": "Was very rude", "order_id": order["id"]},
            headers=auth("customer"),
        )
        assert r.status_code == 201, r.text
    assert (await record(client, rider))["complaints"] == 1

    # Their page leads to every request about their orders, and to what they asked themselves (not to what they asked as
    # somebody's customer). `category=rider`: only what is about the rider.
    async def asks(**more) -> str:
        r = await client.post(
            "/v1/support/tickets",
            json={"category": "other", "description": "Hello", **more},
            headers=auth(rider),
        )
        assert r.status_code == 201, r.text
        return r.json()["id"]

    asked = await asks(role="rider")
    await asks(role="customer", description="Where is my food?")
    uid = (await flow.doc(order["id"])).rider_id
    for status in (None, "active"):
        about = {"rider_id": uid, **({"status": status} if status else {})}
        found = (await client.get("/v1/admin/support/tickets", params=about, headers=auth("support"))).json()
        assert sorted(t["category"] for t in found) == ["missing_item", "other", "rider"]
        assert asked in [t["id"] for t in found]
        about["category"] = "rider"
        found = (await client.get("/v1/admin/support/tickets", params=about, headers=auth("support"))).json()
        assert [t["category"] for t in found] == ["rider"]


async def test_every_night_the_riders_list_gets_new_figures(flow, client):
    order, _ = await delivered(flow)
    uid = (await flow.doc(order["id"])).rider_id
    before = (await client.get("/v1/admin/riders", headers=auth("ops"))).json()
    assert before and all(row["record"] is None for row in before)
    done = await client.post(**DAILY)
    assert done.status_code == 200 and done.json()["rider_records"] >= 3
    rows = {r["uid"]: r for r in (await client.get("/v1/admin/riders", headers=auth("ops"))).json()}
    assert rows[uid]["record"]["delivered"] == 1 and rows[uid]["name"]


# ================================================================================================ the photo
async def with_a_rider(flow) -> tuple[dict, str]:
    """Packed, and the rider has the job."""
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    await flow.ready(order["id"])
    return order, rider


async def collected(flow) -> tuple[dict, str]:
    order, rider = await with_a_rider(flow)
    await flow.collect(order["id"], rider)
    return order, rider


async def test_a_photo_at_the_door(flow, client, container):
    order, rider = await collected(flow)
    url = f"/v1/rider/deliveries/{order['id']}/photo"
    r = await client.post(url, json=as_upload(), headers=auth(rider))
    assert r.status_code == 201 and r.json()["photo_at"], r.text
    for who, path in (
        ("customer", "/v1/orders"),
        ("ops", "/v1/admin/orders"),
        ("support", "/v1/admin/orders"),
    ):
        seen = await flow.get(order["id"], who)
        assert seen["photo_at"] and "proof_photo" not in seen, who
        photo = await client.get(f"{path}/{order['id']}/photo", headers=auth(who))
        assert (photo.status_code, photo.content) == (200, JPEG), who
        assert photo.headers["content-type"] == "image/jpeg" and "no-store" in photo.headers["cache-control"]
    [job] = (await client.get("/v1/rider/deliveries", headers=auth(rider))).json()
    assert job["photo_at"] and "proof_photo" not in job
    for who in ("customer2", "owner"):
        r = await client.get(f"/v1/orders/{order['id']}/photo", headers=auth(who))
        assert r.status_code == 404, who
    # It is no confirmation: the order is still on its way.
    assert (await flow.get(order["id"]))["status"] in ("picked_up", "in_transit")

    better = b"\x89PNG\r\n\x1a\n" + b"better" * 9
    assert (await client.post(url, json=as_upload(better), headers=auth(rider))).status_code == 201
    kept = [data for path, (data, _) in container.proofs.files.files.items() if order["id"] in path]
    assert kept == [better]  # it took the first one's place


async def test_who_may_add_one_and_when(flow, client):
    order, rider = await with_a_rider(flow)
    url = f"/v1/rider/deliveries/{order['id']}/photo"

    async def add(who: str, data: bytes = JPEG) -> int:
        return (await client.post(url, json=as_upload(data), headers=auth(who))).status_code

    assert await add(rider) == 409  # not collected yet
    await flow.collect(order["id"], rider)
    assert await add(next(r for r in ("rider1", "rider2", "rider3") if r != rider)) == 404
    assert await add("customer") == 403
    assert await add(rider, b"%PDF-1.7 no photo") == 422
    assert (await client.get(f"/v1/orders/{order['id']}/photo", headers=auth("customer"))).status_code == 404
    code = (await flow.codes(order["id"]))["delivery_code"]
    r = await client.post(
        f"/v1/rider/deliveries/{order['id']}/deliver", json={"code": code}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text
    assert await add(rider) == 201  # the connection was gone at the door
    await flow.later(order["id"], hours=2)
    assert await add(rider) == 409


async def test_old_photos_are_deleted(flow, client, container):
    order, rider = await collected(flow)
    r = await client.post(f"/v1/rider/deliveries/{order['id']}/photo", json=as_upload(), headers=auth(rider))
    assert r.status_code == 201, r.text
    assert (await client.post(**DAILY)).json()["delivery_photos_removed"] == 0
    photo = (await flow.doc(order["id"])).proof_photo
    old = datetime.now(UTC) - timedelta(days=61)
    await container.repos.orders.update(order["id"], {"proof_photo": {"path": photo.path, "at": old}})
    assert (await client.post(**DAILY)).json()["delivery_photos_removed"] == 1
    assert photo.path not in container.proofs.files.files
    assert (await flow.get(order["id"]))["photo_at"] is None
    assert (await client.post(**DAILY)).json()["delivery_photos_removed"] == 0
