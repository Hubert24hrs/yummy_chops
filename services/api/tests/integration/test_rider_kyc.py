"""Rider sign-up and the one valid ID card the team checks by hand (docs/adr/0039-riders-one-id-card.md)."""

from __future__ import annotations

import base64
from datetime import UTC, datetime

import httpx

from conftest import _p, auth
from gudmeal_api.container import Container
from gudmeal_api.domain.models import ID_TYPES

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.4\n" + b"\x00" * 64

SIGN_UP = {
    "full_name": "Bayo Rider",
    "phone": "+2348033333333",
    "email": "bayo@gmail.com",
    "residential_address": "12 Admiralty Way, Lekki",
}
PHOTO = "/v1/rider/kyc/documents/id_card"


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


async def sign_up(client: httpx.AsyncClient, container: Container) -> dict:
    r = await client.post("/v1/applications/rider", json=SIGN_UP, headers=auth("customer2"))
    assert r.status_code == 201, r.text
    # The app refreshes the sign-in token, which now carries the rider role.
    verifier = getattr(container.verifier, "_fallback", container.verifier)
    verifier.principals["new_rider"] = _p("cust-2", "rider", name="Bayo Rider")
    return r.json()


async def send_id_card(client: httpx.AsyncClient, who: str = "new_rider") -> dict:
    """Everything a rider has to do: say which ID it is, one photo of it, send it."""
    r = await client.put("/v1/rider/kyc", json={"id_type": "voters_card"}, headers=auth(who))
    assert r.status_code == 200, r.text
    r = await client.post(PHOTO, json={"data": b64(JPEG)}, headers=auth(who))
    assert r.status_code == 200 and r.json()["missing"] == [], r.text
    r = await client.post("/v1/rider/kyc/submit", headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def test_a_new_rider_is_verified_with_one_id_card(client, container):
    app = await sign_up(client, container)

    # Signing up gives the rider app at once, with a pending profile: no going online before the team checks.
    assert "rider" in (await container.identity.get_claims("cust-2"))["roles"]
    profile = (await client.get("/v1/rider/profile", headers=auth("new_rider"))).json()
    assert profile["status"] == "pending" and profile["verified_at"] is None
    r = await client.put("/v1/rider/availability", json={"online": True}, headers=auth("new_rider"))
    assert r.status_code == 403 and "checked your ID card" in r.json()["error"]["message"]

    kyc = (await client.get("/v1/rider/kyc", headers=auth("new_rider"))).json()
    assert kyc["status"] == "draft" and kyc["full_name"] == "Bayo Rider" and kyc["editable"] is True
    assert (
        kyc["whatsapp_phone"] == SIGN_UP["phone"]
        and kyc["residential_address"] == SIGN_UP["residential_address"]
    )
    assert [t["key"] for t in kyc["id_types"]] == [
        "national_id",
        "drivers_licence",
        "voters_card",
        "passport",
    ]
    assert list(kyc["documents"]) == ["id_card"] and kyc["documents"]["id_card"]["uploaded"] is False
    assert kyc["missing"] == ["the kind of ID", "a photo of the ID"]
    assert not {"nin", "permanent_address", "guarantors", "changes_needed"} & set(
        kyc
    )  # not asked for any more

    # Nothing can be sent half done, and the team cannot verify somebody who has sent nothing.
    r = await client.post("/v1/rider/kyc/submit", headers=auth("new_rider"))
    assert r.status_code == 422
    assert r.json()["error"]["message"] == "Still to do: the kind of ID; a photo of the ID"
    r = await client.post(
        f"/v1/admin/applications/{app['id']}/decision", json={"approve": True}, headers=auth("admin")
    )
    assert r.status_code == 409, r.text

    kyc = await send_id_card(client)
    assert kyc["status"] == "submitted" and kyc["editable"] is False and kyc["id_type"] == "voters_card"
    # Sent means with the team: no more changes until they answer.
    r = await client.put("/v1/rider/kyc", json={"id_type": "passport"}, headers=auth("new_rider"))
    assert r.status_code == 409 and "with the team" in r.json()["error"]["message"]
    r = await client.post(PHOTO, json={"data": b64(PNG)}, headers=auth("new_rider"))
    assert r.status_code == 409

    # The team sees who it is, which ID it is, and the photo.
    queue = (await client.get("/v1/admin/rider-kyc?status=submitted", headers=auth("admin"))).json()
    assert [(k["uid"], k["id_label"], k["missing"]) for k in queue] == [("cust-2", "Voter's card", 0)]
    detail = (await client.get("/v1/admin/rider-kyc/cust-2", headers=auth("admin"))).json()
    assert detail["id_label"] == ID_TYPES["voters_card"] and detail["earlier_documents"] == []
    photo = await client.get("/v1/admin/rider-kyc/cust-2/documents/id_card", headers=auth("admin"))
    assert (
        photo.status_code == 200 and photo.content == JPEG and photo.headers["content-type"] == "image/jpeg"
    )
    assert photo.headers["cache-control"] == "private, no-store"
    # Who of us looked at it is on record. The riders themselves are not.
    assert (await client.get(PHOTO, headers=auth("new_rider"))).status_code == 200
    log = await client.get("/v1/admin/audit", params={"resource_id": "cust-2"}, headers=auth("admin"))
    opened = [r for r in log.json() if r["action"] == "rider_kyc.document_opened"]
    assert [(r["actor_id"], r["details"]) for r in opened] == [("admin-1", {"document": "id_card"})]

    r = await client.post(
        "/v1/admin/rider-kyc/cust-2/decision", json={"approve": True}, headers=auth("admin")
    )
    assert r.status_code == 200 and r.json()["status"] == "verified", r.text
    profile = (await client.get("/v1/rider/profile", headers=auth("new_rider"))).json()
    assert profile["status"] == "active" and profile["verified_at"]  # the Verified badge
    application = (await client.get("/v1/applications/mine", headers=auth("customer2"))).json()
    assert application[0]["status"] == "approved"
    r = await client.put("/v1/rider/availability", json={"online": True}, headers=auth("new_rider"))
    assert r.status_code == 200 and r.json()["is_online"] is True


async def test_the_team_can_ask_for_another_photo(client, container):
    await sign_up(client, container)
    await send_id_card(client)
    decide = "/v1/admin/rider-kyc/cust-2/decision"

    for empty in (None, "", "   "):  # the rider has to be told what is wrong
        r = await client.post(decide, json={"approve": False, "note": empty}, headers=auth("admin"))
        assert r.status_code == 422 and "what the rider must change" in r.json()["error"]["message"]

    note = "The photo is blurred. Please take it again in daylight."
    r = await client.post(decide, json={"approve": False, "note": note}, headers=auth("admin"))
    assert r.status_code == 200 and r.json()["status"] == "needs_changes"
    told = (await client.get("/v1/me/notifications", headers=auth("new_rider"))).json()[0]
    assert (told["title"], told["body"]) == ("Please send your ID card again", note)

    kyc = (await client.get("/v1/rider/kyc", headers=auth("new_rider"))).json()
    assert kyc["editable"] is True and kyc["review_note"] == note
    r = await client.post(PHOTO, json={"data": b64(PNG)}, headers=auth("new_rider"))
    assert r.status_code == 200
    r = await client.post("/v1/rider/kyc/submit", headers=auth("new_rider"))
    assert r.status_code == 200 and r.json()["status"] == "submitted"
    photo = await client.get("/v1/admin/rider-kyc/cust-2/documents/id_card", headers=auth("admin"))
    assert photo.content == PNG

    r = await client.post(decide, json={"approve": True, "note": "Checked"}, headers=auth("admin"))
    assert r.status_code == 200 and r.json()["status"] == "verified"
    r = await client.post(decide, json={"approve": True}, headers=auth("admin"))
    assert r.status_code == 409 and r.json()["error"]["message"] == "Somebody has decided about it already"


async def test_uploads_are_checked_and_private(client, container):
    await sign_up(client, container)

    async def upload(data: bytes | str, kind: str = "id_card") -> httpx.Response:
        payload = data if isinstance(data, str) else b64(data)
        return await client.post(
            f"/v1/rider/kyc/documents/{kind}", json={"data": payload}, headers=auth("new_rider")
        )

    assert (await upload(b"GIF89a" + b"\x00" * 30)).status_code == 422  # not a JPEG, PNG or WebP
    assert (await upload(PDF)).status_code == 422  # a photo, not a scan
    assert (await upload("not base64!")).status_code == 422
    assert (await upload(b"\xff\xd8\xff" + b"\x00" * (5 * 1024 * 1024))).status_code == 422  # over 5 MB
    # An app from before asks for papers nobody needs any more: say what to do.
    old = await upload(JPEG, "hackney_permit")
    assert old.status_code == 404 and "update the app" in old.json()["error"]["message"]
    assert (await upload("data:image/png;base64," + b64(PNG))).status_code == 200  # a browser's data URL

    own = await client.get(PHOTO, headers=auth("new_rider"))
    assert own.status_code == 200 and own.content == PNG
    # Another rider cannot see it, and neither can a customer.
    assert (
        await client.get("/v1/admin/rider-kyc/cust-2/documents/id_card", headers=auth("rider1"))
    ).status_code == 403
    assert (await client.get(PHOTO, headers=auth("rider1"))).status_code == 404  # their own: none
    assert (await client.get("/v1/admin/rider-kyc/cust-2", headers=auth("customer"))).status_code == 403
    assert (await client.get("/v1/rider/kyc", headers=auth("customer"))).status_code == 403

    r = await client.put("/v1/rider/kyc", json={"id_type": "library_card"}, headers=auth("new_rider"))
    assert r.status_code == 422, r.text
    for form in ({}, {"nin": "12345678901", "permanent_address": "4 Ogui Road"}):  # an app from before
        r = await client.put("/v1/rider/kyc", json=form, headers=auth("new_rider"))
        assert r.status_code == 422 and "update the app" in r.json()["error"]["message"], r.text


async def test_turning_down_a_sign_up_keeps_the_rider_offline(client, container):
    app = await sign_up(client, container)
    r = await client.post(
        f"/v1/admin/applications/{app['id']}/decision",
        json={"approve": False, "reason": "Under 18"},
        headers=auth("admin"),
    )
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    profile = (await client.get("/v1/rider/profile", headers=auth("new_rider"))).json()
    assert profile["status"] == "suspended"
    assert (await client.get("/v1/rider/kyc", headers=auth("new_rider"))).json()["status"] == "rejected"
    # On our team's list it is no rider who was suspended for something.
    riders = (await client.get("/v1/admin/riders", headers=auth("ops"))).json()
    assert {r["uid"]: (r["status"], r["kyc_status"]) for r in riders}["cust-2"] == ("suspended", "rejected")
    page = (await client.get("/v1/admin/riders/cust-2/record", headers=auth("ops"))).json()
    assert page["rider"]["kyc_status"] == "rejected"
    r = await client.put("/v1/rider/availability", json={"online": True}, headers=auth("new_rider"))
    assert r.status_code == 403
    r = await client.post(PHOTO, json={"data": b64(JPEG)}, headers=auth("new_rider"))
    assert r.status_code == 409 and "turned down" in r.json()["error"]["message"]
    assert (await set_status(client, "cust-2", "active")).status_code == 409  # no way round the ID card

    # They sign up again, and the team decides once more.
    again = SIGN_UP | {"full_name": "Adebayo Rider", "phone": "+2348044444444"}
    r = await client.post("/v1/applications/rider", json=again, headers=auth("customer2"))
    assert r.status_code == 201, r.text
    kyc = (await client.get("/v1/rider/kyc", headers=auth("new_rider"))).json()
    assert (kyc["status"], kyc["editable"], kyc["review_note"]) == ("draft", True, None)
    assert (kyc["full_name"], kyc["whatsapp_phone"]) == ("Adebayo Rider", "+2348044444444")
    profile = (await client.get("/v1/rider/profile", headers=auth("new_rider"))).json()
    assert (profile["status"], profile["name"]) == ("pending", "Adebayo Rider")
    online = {"url": "/v1/rider/availability", "json": {"online": True}, "headers": auth("new_rider")}
    assert (await client.put(**online)).status_code == 403
    await send_id_card(client)
    r = await client.post(
        f"/v1/admin/applications/{r.json()['id']}/decision", json={"approve": True}, headers=auth("admin")
    )
    assert r.status_code == 200, r.text
    assert (await client.put(**online)).status_code == 200


async def set_status(client: httpx.AsyncClient, uid: str, status: str) -> httpx.Response:
    return await client.put(
        f"/v1/admin/riders/{uid}/status",
        json={"status": status, "reason": "Called them on the phone"},
        headers=auth("admin"),
    )


async def test_only_the_id_card_lets_a_new_rider_go_online(client, container):
    await sign_up(client, container)
    r = await set_status(client, "cust-2", "active")
    assert r.status_code == 409 and "under Riders' ID cards" in r.json()["error"]["message"]
    await send_id_card(client)
    decide = {
        "url": "/v1/admin/rider-kyc/cust-2/decision",
        "json": {"approve": True},
        "headers": auth("admin"),
    }
    assert (await set_status(client, "cust-2", "suspended")).status_code == 204
    r = await client.post(**decide)  # verifying must not end a suspension on the side
    assert r.status_code == 409 and "suspended" in r.json()["error"]["message"]
    await container.repos.riders.update("cust-2", {"status": "pending"})
    assert (await client.post(**decide)).status_code == 200
    # A verified rider can be suspended and brought back; so can one from before there were checks.
    for uid, who in (("cust-2", "new_rider"), ("demo-rider-1", "rider1")):
        assert (await set_status(client, uid, "suspended")).status_code == 204
        assert (await client.get("/v1/rider/kyc", headers=auth(who))).json()["suspended"] is True
        assert (await set_status(client, uid, "active")).status_code == 204
        assert (await client.get("/v1/rider/kyc", headers=auth(who))).json()["suspended"] is False
        titles = [n.title for n in container.notifier.sent if n.recipient_uid == uid]
        assert titles[-2:] == ["Your rider account is suspended", "You can take deliveries again"]
        assert (await container.repos.riders.get(uid)).status == "active"


async def test_a_suspended_rider_reads_so_in_every_answer(client, container):
    """Suspended before their ID card was accepted: they can still send it, and the app goes on saying what comes first."""
    await sign_up(client, container)
    assert (await set_status(client, "cust-2", "suspended")).status_code == 204
    who = {"headers": auth("new_rider")}
    for r in (
        await client.put("/v1/rider/kyc", json={"id_type": "passport"}, **who),
        await client.post(PHOTO, json={"data": b64(JPEG)}, **who),
        await client.post("/v1/rider/kyc/submit", **who),
    ):
        assert r.status_code == 200 and r.json()["suspended"] is True, r.text
    # The end of the suspension is no check of the card, also when the suspension was said twice.
    assert (await set_status(client, "cust-2", "suspended")).status_code == 204
    assert (await set_status(client, "cust-2", "active")).status_code == 204
    rider = await container.repos.riders.get("cust-2")
    assert rider.status == "pending" and rider.suspended_from is None
    assert container.notifier.sent[-1].title == "Your suspension is over"


async def test_a_sign_up_that_stops_half_way_can_simply_be_sent_again(client, container, monkeypatch):
    """The sign-in service failed while the rider role was being given: the application must not be left behind on its
    own, answering "already under review" to someone who has no rider app (audit of 24 December 2026)."""
    real = container.identity.set_claims

    async def down(*args, **kwargs):
        raise RuntimeError("sign-in service unavailable")

    monkeypatch.setattr(container.identity, "set_claims", down)
    try:
        first = await client.post("/v1/applications/rider", json=SIGN_UP, headers=auth("customer2"))
        assert first.status_code == 500
    except RuntimeError:
        pass  # the test client passes the server's own error on
    monkeypatch.setattr(container.identity, "set_claims", real)

    again = await client.post("/v1/applications/rider", json=SIGN_UP, headers=auth("customer2"))
    assert again.status_code == 201, again.text
    assert "rider" in (await container.identity.get_claims("cust-2"))["roles"]
    mine = await client.get("/v1/applications/mine", headers=auth("customer2"))
    assert len(mine.json()) == 1


async def test_a_photo_sent_again_as_another_kind_of_file_leaves_no_old_copy(client, container):
    """The new photo has another name in storage (.png, .jpg), so the old one stayed there for good, unseen by anyone."""
    await sign_up(client, container)
    files = container.kyc.files
    for photo in (PNG, JPEG, JPEG):
        r = await client.post(PHOTO, json={"data": b64(photo)}, headers=auth("new_rider"))
        assert r.status_code == 200, r.text
    mine = [path for path in files.files if "/kyc/id_card." in path]
    assert len(mine) == 1 and mine[0].endswith("id_card.jpg")
    r = await client.get(PHOTO, headers=auth("new_rider"))
    assert r.status_code == 200 and r.content == JPEG


async def earlier_rider(container: Container, status: str) -> None:
    """A rider's file as the longer form left it (ADR-0027)."""
    path = "applications/demo-rider-1/kyc/guarantor_1_form.pdf"
    await container.kyc.files.put(path, PDF, "application/pdf")
    sent = datetime(2026, 12, 1, 9, tzinfo=UTC).isoformat()
    form = {"path": path, "content_type": "application/pdf", "size": len(PDF), "uploaded_at": sent}
    await container.repos.store.set(
        "rider_kyc/demo-rider-1",
        {
            "uid": "demo-rider-1",
            "status": status,
            "full_name": "Chidi Okafor",
            "whatsapp_phone": "+2348030000001",
            "residential_address": "1 Admiralty Way, Lekki",
            "permanent_address": "4 Ogui Road, Enugu",
            "nin": "12345678901",
            "documents": {"guarantor_1_form": form},
            "guarantors": [{"name": "Ada Obi", "phone": "+2348011111111"}, {"name": "Musa Bello"}],
            "changes_needed": ["plate_number"],
            "submitted_at": sent,
        },
    )


async def test_riders_who_filled_in_the_longer_form_keep_what_they_have(client, container):
    await earlier_rider(container, "verified")
    r = await client.put("/v1/rider/availability", json={"online": True}, headers=auth("rider1"))
    assert r.status_code == 200, r.text  # verified stays verified
    mine = (await client.get("/v1/rider/kyc", headers=auth("rider1"))).json()
    assert mine["status"] == "verified" and mine["editable"] is False
    assert "nin" not in mine and list(mine["documents"]) == ["id_card"]

    # The team can still open what was sent then.
    detail = (await client.get("/v1/admin/rider-kyc/demo-rider-1", headers=auth("admin"))).json()
    assert [(d["kind"], d["label"]) for d in detail["earlier_documents"]] == [
        ("guarantor_1_form", "Guarantor 1: signed form")
    ]
    assert detail["id_label"] is None
    form = await client.get(
        "/v1/admin/rider-kyc/demo-rider-1/documents/guarantor_1_form", headers=auth("admin")
    )
    assert form.status_code == 200 and form.content == PDF


async def test_the_longer_form_alone_verifies_nobody(client, container):
    """Sent before the ID card was the check: the team asks for the card."""
    await earlier_rider(container, "submitted")
    decide = {"url": "/v1/admin/rider-kyc/demo-rider-1/decision", "headers": auth("admin")}
    r = await client.post(**decide, json={"approve": True})
    assert r.status_code == 409 and "not sent their ID card" in r.json()["error"]["message"]
    r = await client.post(**decide, json={"approve": False, "note": "Please send a photo of your ID card"})
    assert r.status_code == 200, r.text
    await send_id_card(client, "rider1")
    r = await client.post(**decide, json={"approve": True})
    assert r.status_code == 200 and r.json()["status"] == "verified", r.text


async def test_a_rider_half_way_through_the_longer_form_only_needs_the_id_card(client, container):
    await earlier_rider(container, "needs_changes")
    mine = (await client.get("/v1/rider/kyc", headers=auth("rider1"))).json()
    assert mine["editable"] is True and mine["missing"] == ["the kind of ID", "a photo of the ID"]
    assert (await send_id_card(client, "rider1"))["status"] == "submitted"
    detail = (await client.get("/v1/admin/rider-kyc/demo-rider-1", headers=auth("admin"))).json()
    assert detail["documents"]["id_card"]["uploaded"] and len(detail["earlier_documents"]) == 1
