"""The rules behind notices, and what is handed to Google (ADR-0037)."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from firebase_admin import _messaging_encoder, exceptions, messaging

from gudmeal_api.domain.dispatch import acceptance_rate
from gudmeal_api.domain.notices import (
    JOB_SOUND,
    JOBS_CHANNEL,
    RULES,
    Notice,
    PhoneApp,
    apps_for,
    kinds_in,
    tag_for,
)
from gudmeal_api.services.notices import FcmSender, PushMessage, PushOutcome, phone_key

ON_PHONES = (PhoneApp.CUSTOMER, PhoneApp.RIDER)


def test_every_kind_has_a_rule():
    assert set(RULES) == set(Notice)
    for kind, rule in RULES.items():
        # What a shop hears: its own news, and its owner that somebody changed the bank account.
        assert (PhoneApp.SHOP in rule.apps) == (kind in (Notice.SHOP, Notice.BUSINESS))
        assert timedelta(0) < rule.lifetime <= timedelta(days=1)  # never Google's four weeks


def test_a_job_offer_wakes_the_phone_with_its_own_ring():
    rule = RULES[Notice.JOB_OFFER]
    assert rule.apps == (PhoneApp.RIDER,) and rule.urgent and rule.channel == JOBS_CHANNEL
    assert rule.sound == "new_job"


def test_a_newer_notice_about_the_same_order_takes_the_older_ones_place():
    assert tag_for(Notice.ORDER, {"order_id": "o1", "status": "paid"}) == "order-o1"
    assert tag_for(Notice.JOB, {"order_id": "o1"}) == "job-o1"  # a rider can be the customer of another order
    assert tag_for(Notice.JOB_OFFER, {"assignment_id": "a1"}) == "offer"
    assert tag_for(Notice.PLUS, {"order_id": "o1"}) is None
    assert tag_for(Notice.ORDER, {}) is None


def test_our_answer_belongs_to_where_it_was_asked():
    for app in PhoneApp:
        assert apps_for(Notice.SUPPORT, {"ticket_id": "t1", "role": app.value}) == (app,)
        assert Notice.SUPPORT in kinds_in(app)
    assert apps_for(Notice.SUPPORT, {"ticket_id": "t1"}) == ON_PHONES  # from before it said so
    assert apps_for(Notice.ORDER, {"role": "rider"}) == (PhoneApp.CUSTOMER,)
    assert all(Notice.JOB_OFFER not in kinds_in(app) for app in PhoneApp)
    assert {kind for app in PhoneApp for kind in kinds_in(app)} == {*Notice} - {Notice.JOB_OFFER}


def test_a_phones_record_is_named_after_a_fingerprint():
    key = phone_key("any/text:Google likes")
    assert len(key) == 40 and key.isalnum() and key != phone_key("another")


INSTALLATION_ID = "fExampleInstallation-1"
#: What Google's library can answer with on a phone whose Google Play services are from before March 2026.
OLD_TOKEN = f"{INSTALLATION_ID}:APA91b{'x' * 134}"
QUIET_NEWS = PushMessage("Paid", "₦2,000", {"kind": "plus"}, "account_v1", False, timedelta(days=1))


def sent_to_google(message: PushMessage, address: str = INSTALLATION_ID) -> dict:
    """One phone's message exactly as the library sends it (it checks every field on the way)."""
    envelope = FcmSender.envelope(message, address)
    return json.loads(json.dumps(_messaging_encoder.MessageEncoder().default(envelope)))


def test_what_google_gets_for_a_job_offer():
    got = sent_to_google(
        PushMessage(
            title="New delivery offer",
            body="Pickup at Jollof Junction",
            data={"kind": "job_offer", "assignment_id": "a1"},
            channel=JOBS_CHANNEL,
            urgent=True,
            lifetime=timedelta(seconds=44.5),
            tag="offer",
            sound="new_job",
        )
    )
    assert got == {
        "fid": INSTALLATION_ID,
        "notification": {"title": "New delivery offer", "body": "Pickup at Jollof Junction"},
        "data": {"kind": "job_offer", "assignment_id": "a1"},
        "android": {
            "priority": "high",
            "ttl": "44.500000000s",
            "notification": {
                "channel_id": "jobs_v1",
                "tag": "offer",
                "sound": "new_job",
                "notification_priority": "PRIORITY_HIGH",
            },
        },
    }


def test_what_google_gets_for_a_shops_browser():
    message = PushMessage(
        title="Payment received",
        body="Order YC-ABC123 · ₦4,000 paid. Confirm the order to start.",
        data={"kind": "shop", "order_id": "o1"},
        channel="account_v1",
        urgent=True,
        lifetime=timedelta(minutes=8),
        tag="shop-o1",
        in_browser=True,
    )
    got = sent_to_google(message)
    assert "android" not in got and got["data"] == {"kind": "shop", "order_id": "o1"}
    assert got["webpush"] == {
        "headers": {"TTL": "480", "Urgency": "high"},
        "notification": {"tag": "shop-o1", "renotify": True, "requireInteraction": True},
    }


def test_what_google_gets_for_quiet_news():
    got = sent_to_google(QUIET_NEWS)
    assert got["android"]["priority"] == "normal" and got["android"]["ttl"] == "86400s"
    assert "tag" not in got["android"]["notification"]


@pytest.mark.filterwarnings("ignore:Message.token is deprecated:DeprecationWarning")
def test_a_phone_with_older_google_services_is_told_the_old_way():
    got = sent_to_google(QUIET_NEWS, OLD_TOKEN)
    assert got["token"] == OLD_TOKEN and "fid" not in got  # Google refuses such a token as `fid`


@pytest.mark.filterwarnings("ignore:Message.token is deprecated:DeprecationWarning")
async def test_every_phone_keeps_its_own_answer(monkeypatch):
    async def google(messages):
        [message] = messages
        if message.fid == BROKEN:
            raise exceptions.UnknownError("no sign-in for the server just now")
        gone = message.token == OLD_TOKEN
        error = messaging.UnregisteredError("gone") if gone else None
        return SimpleNamespace(responses=[SimpleNamespace(success=not gone, exception=error)])

    BROKEN = "fExampleInstallation-3"
    monkeypatch.setattr(messaging, "send_each_async", google)
    phones = [INSTALLATION_ID, OLD_TOKEN, BROKEN, "fExampleInstallation-2"]
    answers = await FcmSender().send(QUIET_NEWS, phones)
    assert [a.outcome for a in answers] == [
        PushOutcome.SENT,
        PushOutcome.GONE,
        PushOutcome.BUSY,
        PushOutcome.SENT,
    ]


@pytest.mark.parametrize(
    ("answers", "outcome"),
    [
        (["dropped", "sent"], PushOutcome.SENT),
        (["dropped", "dropped"], PushOutcome.BUSY),  # the later tries are for this
        (["busy"], PushOutcome.BUSY),  # Google answered: not at once again
        (["gone"], PushOutcome.GONE),
    ],
)
async def test_a_dropped_connection_is_tried_again_at_once(monkeypatch, answers, outcome):
    """A job offer is over before the later tries."""
    said = {
        "sent": messaging.SendResponse({"name": "projects/p/messages/1"}, None),
        "dropped": messaging.SendResponse(None, exceptions.UnavailableError("no connection")),
        "busy": messaging.SendResponse(
            None, exceptions.UnavailableError("later", http_response=SimpleNamespace(status_code=503))
        ),
        "gone": messaging.SendResponse(None, messaging.UnregisteredError("gone")),
    }
    left = list(answers)

    async def google(envelopes):
        return SimpleNamespace(responses=[said[left.pop(0)]])

    monkeypatch.setattr(messaging, "send_each_async", google)
    [result] = await FcmSender().send(QUIET_NEWS, [INSTALLATION_ID])
    assert (result.outcome, left) == (outcome, [])


async def test_google_may_not_keep_us_waiting(monkeypatch):
    """The task behind a notice has to end within a minute. The phone that got the news does not get it again because
    another one is slow, and a message we gave up on is not sent after all."""
    slow, sent = "fExampleInstallation-2", []

    async def google(messages):
        [message] = messages
        if message.fid == slow:
            await asyncio.sleep(0.2)
        sent.append(message.fid)
        return SimpleNamespace(responses=[SimpleNamespace(success=True, exception=None)])

    monkeypatch.setattr(messaging, "send_each_async", google)
    monkeypatch.setattr(FcmSender, "TIME_LIMIT", 0.05)
    answers = await FcmSender().send(QUIET_NEWS, [slow, INSTALLATION_ID])
    assert [a.outcome for a in answers] == [PushOutcome.BUSY, PushOutcome.SENT]
    await asyncio.sleep(0.3)
    assert sent == [INSTALLATION_ID]


@pytest.mark.parametrize(
    ("error", "outcome"),
    [
        (messaging.UnregisteredError("gone"), PushOutcome.GONE),
        (messaging.SenderIdMismatchError("another project's app"), PushOutcome.GONE),
        (messaging.QuotaExceededError("slow down"), PushOutcome.BUSY),
        (exceptions.UnavailableError("busy"), PushOutcome.BUSY),
        (exceptions.InternalError("oops"), PushOutcome.BUSY),
        (exceptions.UnknownError("no connection"), PushOutcome.BUSY),
        (exceptions.InvalidArgumentError("bad ID or message"), PushOutcome.REFUSED),
        (exceptions.PermissionDeniedError("no role"), PushOutcome.REFUSED),
    ],
)
def test_what_an_answer_from_google_means(error, outcome):
    assert FcmSender.reason_for(error).outcome == outcome


@pytest.mark.parametrize(
    ("accepted", "received", "rate"),
    [(0, 0, 1.0), (0, 2, 0.0), (1, 4, 0.25), (3, 3, 1.0), (5, 4, 1.0), (2, 0, 1.0)],
)
def test_an_acceptance_rate_is_never_above_one(accepted, received, rate):
    assert acceptance_rate(accepted, received) == rate


# --- the server and the apps: the same names on both sides, or notices arrive silent or open nothing
REPO = Path(__file__).parents[4]
SHARED = (REPO / "mobile/core/lib/src/notices.dart").read_text(encoding="utf-8")


def channels_in(app: PhoneApp) -> dict[str, str | None]:
    """The channels an app makes on the phone, in its own order, each with its ring."""
    made = {
        name: (channel_id, ring or None)
        for name, channel_id, ring in re.findall(
            r"const (\w+)Channel\s*=\s*NoticeChannel\('(\w+)'[^;]*?(?:ring: '(\w+)')?\);", SHARED
        )
    }
    [listed] = re.findall(rf"PhoneApp\.{app} => const \[([^\]]+)\]", SHARED)
    return dict(made[name] for name in re.findall(r"(\w+)Channel", listed))


def test_the_apps_know_every_kind_and_name_themselves_as_the_server_does():
    [kinds] = re.findall(r"enum NoticeKind \{(.*?);", SHARED, re.S)
    known = set(re.findall(r"^  \w+\('(\w+)'\)", kinds, re.M))
    assert known == {str(kind) for kind, rule in RULES.items() if set(rule.apps) & set(ON_PHONES)}
    [apps] = re.findall(r"enum PhoneApp \{ ([\w, ]+) \}", SHARED)
    assert apps.split(", ") == [str(app) for app in ON_PHONES]


@pytest.mark.parametrize("app", ON_PHONES)
def test_the_apps_make_the_channels_the_server_sends_to(app):
    channels = channels_in(app)
    assert set(channels) == {rule.channel for rule in RULES.values() if app in rule.apps}
    resources = REPO / f"mobile/{app}/android/app/src/main/res"
    kept = (resources / "raw/keep.xml").read_text(encoding="utf-8")
    assert "@drawable/ic_notice" in kept
    for channel, ring in channels.items():
        assert ring == (JOB_SOUND if channel == JOBS_CHANNEL else None)
        if ring:
            assert (resources / f"raw/{ring}.wav").is_file() and f"@raw/{ring}" in kept


@pytest.mark.parametrize("app", ON_PHONES)
def test_what_android_shows_by_itself_looks_the_same(app):
    main = REPO / f"mobile/{app}/android/app/src/main"
    manifest = (main / "AndroidManifest.xml").read_text(encoding="utf-8")
    settings = dict(
        re.findall(r'<meta-data\s+android:name="([\w.]+)"\s+android:(?:value|resource)="([^"]+)"', manifest)
    )
    google = "com.google.firebase.messaging.default_notification_"
    assert settings[google + "channel_id"] in channels_in(app)
    assert settings[google + "icon"] == "@drawable/ic_notice"
    assert len(list((main / "res").glob("drawable-*/ic_notice.png"))) == 5
    # The address is an installation ID, asked for by the app itself once somebody is signed in.
    assert settings["firebase_messaging_installation_id_enabled"] == "true"
    assert settings["firebase_messaging_auto_init_enabled"] == "false"
    assert settings["firebase_analytics_collection_enabled"] == "false"

    brand = json.loads((REPO / "packages/tokens/tokens.json").read_text(encoding="utf-8"))
    red = brand["color"]["light"]["primary-strong"].lstrip("#").upper()
    assert settings[google + "color"] == "@color/notice_colour"
    assert f'"notice_colour">#{red}<' in (main / "res/values/notices.xml").read_text(encoding="utf-8")
    assert f"Color(0xFF{red})" in (REPO / "mobile/core/lib/src/notices_android.dart").read_text(
        encoding="utf-8"
    )


def test_the_apps_take_away_notices_by_the_tags_the_server_gives():
    assert f"const offerTag = '{RULES[Notice.JOB_OFFER].tag}';" in SHARED
    customer = (REPO / "mobile/customer/lib/features/notices/notices.dart").read_text(encoding="utf-8")
    for kind in (Notice.ORDER, Notice.GROUP_ORDER):
        tag = re.sub(r"\{\w+\}", "$id", RULES[kind].tag)
        assert f"notices.clear('{tag}')" in customer
