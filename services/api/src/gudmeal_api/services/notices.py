"""Telling people: a note in their inbox and a notice on the phones signed in to their account (ADR-0037).

`Notifier.notify_user` writes the note and leaves the sending to a task, so Google being slow or down never holds up
the order (or whatever the notice is about). The task sends it to the phones of that account, tries again only the ones
that could not be reached for a passing reason, and forgets a phone only when Google says it is gone.

Some news also goes out by text message, e-mail or WhatsApp, where those are set up (ADR-0044): each by a task of its own,
and never twice."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import uuid
from collections import deque
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, NamedTuple, Protocol

from ..domain.models import AssignmentStatus, CustomerProfile, NoticeChoices, Notification, PushDevice
from ..domain.notices import (
    CAN_BE_QUIET,
    RULES,
    Notice,
    PhoneApp,
    Way,
    apps_for,
    kinds_in,
    page_for,
    sms_text,
    tag_for,
)
from ..domain.order_rules import MOVING
from ..domain.people import international
from ..errors import Conflict
from ..logging_setup import log_event
from ..repositories import Repositories, to_doc
from ..repositories.store import Filter
from .channels import Channels, NotSent
from .infra import IdentityAdmin, TaskQueue

logger = logging.getLogger(__name__)

TASK_SEND_NOTICE = "/internal/tasks/send-notice"
#: Seconds until phones that could not be reached are tried again. (Google's library has already tried a few times by
#: then, and after "too many messages" Google asks for a minute at least.)
RETRY_AFTER = (60, 300)
#: Phones kept for one account in one app; past it the one not seen for longest goes.
MAX_PHONES = 5


def utcnow() -> datetime:
    return datetime.now(UTC)


TOLD = {"id", "title", "body", "created_at", "queued_at", "sent", "read_at"}  # what the team sees of a notice
INBOX = {"id", "kind", "title", "body", "data", "created_at", "read_at"}  # what the person themselves sees
#: Unread news is counted up to here ("99+").
MANY = 100
#: Seconds to wait before a notice that could not be saved is saved again.
SAVE_AGAIN = (0.2, 1.0)


def _belongs(note: Notification, app: PhoneApp | None) -> bool:
    return app is None or note.kind is None or app in apps_for(Notice(note.kind), note.data)


def _of_app(app: PhoneApp | None) -> list[Filter]:
    return [] if app is None else [("kind", "in", [kind.value for kind in kinds_in(app)])]


def phone_key(installation_id: str) -> str:
    """The id of a phone's record. The installation ID itself is any text Google likes, so it cannot name a document."""
    return hashlib.sha256(installation_id.encode()).hexdigest()[:40]


# ------------------------------------------------------------------------------------------------
# The way to the phone
# ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PushMessage:
    title: str
    body: str
    data: dict[str, str]
    channel: str
    urgent: bool
    lifetime: timedelta
    tag: str | None = None
    sound: str = "default"
    in_browser: bool = False


class PushOutcome(StrEnum):
    SENT = "sent"
    GONE = "gone"  # the app was removed, or signed out: this phone is not coming back under this ID
    BUSY = "busy"  # Google could not take it now: worth another try
    REFUSED = "refused"  # wrong in itself: trying again changes nothing


class PushResult(NamedTuple):
    outcome: PushOutcome
    reason: str = ""


class PushSender(Protocol):
    async def send(self, message: PushMessage, installation_ids: Sequence[str]) -> list[PushResult]:
        """One result for each installation, in the same order."""
        ...


class FcmSender:
    """Firebase Cloud Messaging, addressed by installation ID (Google is retiring registration tokens)."""

    INSTALLATION_ID = re.compile(r"[\w-]{22}", re.ASCII)
    #: Seconds for one phone. The task behind a notice has to end within a minute; what did not get through is tried
    #: again later anyway.
    TIME_LIMIT = 20

    async def send(self, message: PushMessage, installation_ids: Sequence[str]) -> list[PushResult]:
        envelopes = [self.envelope(message, address) for address in installation_ids]
        return list(await asyncio.gather(*(self._send_one(e) for e in envelopes)))

    async def _send_one(self, envelope: Any) -> PushResult:
        """Each phone by itself, so a slow one does not cost the others their answer, and without a thread: that could
        not be stopped, and would send the message after we had given up on it."""
        try:
            return await asyncio.wait_for(self._ask_google(envelope), self.TIME_LIMIT)
        except TimeoutError:
            return PushResult(PushOutcome.BUSY, "timeout")
        except Exception as error:
            logger.exception("push failed")
            return PushResult(PushOutcome.BUSY, type(error).__name__)

    async def _ask_google(self, envelope: Any) -> PushResult:
        from firebase_admin import messaging

        for again in (True, False):
            [answer] = (await messaging.send_each_async([envelope])).responses
            if answer.success:
                break
            result = self.reason_for(answer.exception)
            # The connection dropped before Google answered. A job offer is over before the later tries.
            if not (again and result.outcome is PushOutcome.BUSY and answer.exception.http_response is None):
                return result
        return PushResult(PushOutcome.SENT)

    @classmethod
    def envelope(cls, message: PushMessage, address: str) -> Any:
        from firebase_admin import messaging

        # On a phone whose Google Play services are from before March 2026, Google's library may give the app an
        # old-style token instead. `fid` refuses those; `token` takes both kinds until Google removes it.
        kind = "fid" if cls.INSTALLATION_ID.fullmatch(address) else "token"
        if message.in_browser:
            return messaging.Message(
                **{kind: address},
                notification=messaging.Notification(title=message.title, body=message.body),
                data=message.data,
                webpush=messaging.WebpushConfig(
                    headers={
                        "TTL": str(int(message.lifetime.total_seconds())),
                        "Urgency": "high" if message.urgent else "normal",
                    },
                    # Stays until somebody looks at it, and rings again when newer news takes its place.
                    notification=messaging.WebpushNotification(
                        tag=message.tag, renotify=message.tag is not None, require_interaction=message.urgent
                    ),
                ),
            )
        return messaging.Message(
            **{kind: address},
            # With a notification in it the phone shows the notice itself, also when the app is closed.
            notification=messaging.Notification(title=message.title, body=message.body),
            data=message.data,
            android=messaging.AndroidConfig(
                priority="high" if message.urgent else "normal",
                ttl=message.lifetime,
                notification=messaging.AndroidNotification(
                    channel_id=message.channel,
                    tag=message.tag,
                    priority="high" if message.urgent else "default",  # Android 7, which has no channels
                    sound=message.sound,
                ),
            ),
        )

    @staticmethod
    def reason_for(error: Exception | None) -> PushResult:
        from firebase_admin import exceptions, messaging

        name = type(error).__name__
        # A sender mismatch is an app of another Firebase project: this server can never reach it.
        if isinstance(error, messaging.UnregisteredError | messaging.SenderIdMismatchError):
            return PushResult(PushOutcome.GONE, name)
        passing = (
            exceptions.UnavailableError,
            exceptions.InternalError,
            exceptions.ResourceExhaustedError,
            exceptions.DeadlineExceededError,
            exceptions.UnknownError,
        )
        return PushResult(PushOutcome.BUSY if isinstance(error, passing) else PushOutcome.REFUSED, name)


# ------------------------------------------------------------------------------------------------
# Notifier
# ------------------------------------------------------------------------------------------------


class Notifier:
    """Without a `sender` and `channels` (local and test servers) notices only go to the inbox."""

    def __init__(
        self,
        repos: Repositories,
        *,
        tasks: TaskQueue | None = None,
        sender: PushSender | None = None,
        channels: Channels | None = None,
        identity: IdentityAdmin | None = None,
        web_url: str = "",
        partner_url: str = "",
    ) -> None:
        self.repos = repos
        self.tasks = tasks
        self.sender = sender
        self.channels = channels or Channels()
        self.identity = identity
        self.web_url = web_url.rstrip("/")
        self.partner_url = partner_url.rstrip("/")
        self.sent: deque[Notification] = deque(maxlen=500)  # the latest, for tests

    async def notify_user(
        self,
        uid: str,
        title: str,
        body: str,
        data: dict[str, str] | None = None,
        *,
        kind: Notice,
        until: datetime | None = None,
        once: str | None = None,
        also: Collection[Way] = (),
    ) -> None:
        """`until`: when the news is out of date (a delivery offer); otherwise as long as its kind is worth sending.
        `once`: what the notice is about, for a sender that may run twice (events arrive at least once): a person is
        told of it a single time, also when the first run stopped half-way. `also`: worth a text message or an e-mail
        too, for those who have not got the app or not looked."""
        now = utcnow()
        ways = self._ways(kind, also)
        note = Notification(
            id=hashlib.sha256(f"{uid}:{once}".encode()).hexdigest()[:32] if once else uuid.uuid4().hex,
            recipient_uid=uid,
            kind=kind,
            title=title,
            body=body,
            data=data or {},
            tag=tag_for(kind, data or {}),
            created_at=now,
            push_until=until or now + RULES[kind].lifetime,
            ways=ways,
            queued_at=None if ways else now,  # it is in the inbox: nothing is left to do
        )
        try:
            if not await self._save(note, once):
                return  # told already
            self.sent.append(note)
            if ways:
                await self._hand_over(note)
        except Exception:
            logger.exception("notification failed", extra={"extra_fields": {"uid": uid}})
        # Not the title: it can say what somebody bought.
        log_event(logger, "notification", uid=uid, kind=kind.value, note_id=note.id)

    def _ways(self, kind: Notice, also: Collection[Way]) -> list[Way]:
        if self.tasks is None:
            return []
        rule = RULES[kind]
        ways = {Way.APP} if self.sender is not None and rule.apps else set()
        return sorted(ways | ((rule.also | set(also)) & self.channels.ways))

    async def _hand_over(self, note: Notification) -> None:
        assert self.tasks is not None
        for way in [Way.APP] if note.ways is None else note.ways:
            task = {"note_id": note.id} if way == Way.APP else {"note_id": note.id, "way": way.value}
            await self.tasks.enqueue(TASK_SEND_NOTICE, task)
        await self.repos.notifications.update(note.id, {"queued_at": utcnow()})

    async def send_forgotten(self) -> int:
        """Repair (sweep job): notices that were written down but never handed over for sending, because the server
        stopped in between or the queue could not be reached. Old news is not sent any more (`push_until`). Those without
        `ways` were written, and sent, by the version before."""
        if self.tasks is None or (self.sender is None and not self.channels.ways):
            return 0
        now = utcnow()
        left = await self.repos.notifications.find(
            where=[
                ("queued_at", "==", None),
                ("created_at", ">=", now - timedelta(hours=1)),
                ("created_at", "<=", now - timedelta(minutes=2)),
            ],
            limit=200,
        )
        sent = 0
        for note in left:
            if note.ways is not None and note.push_until is not None and note.push_until > now:
                await self._hand_over(note)
                sent += 1
        return sent

    async def _save(self, note: Notification, once: str | None) -> bool:
        """Whether the notice still has to be sent. The step it tells of is done, and nobody comes back to tell of it: when
        the database does not answer, it is asked again."""
        for wait in (*SAVE_AGAIN, None):
            try:
                await self.repos.notifications.create(note)
                return True
            except Conflict:
                # Without `once` the id is new, so it is there because a write that seemed to fail did not. With it, an
                # earlier run saved the notice, and may have stopped before handing it over.
                saved = await self.repos.notifications.get(note.id) if once else note
                return saved is not None and saved.queued_at is None
            except Exception:
                if wait is None:
                    raise
                await asyncio.sleep(wait)
        raise AssertionError("not reached")

    async def notify_restaurant(
        self,
        restaurant_id: str,
        title: str,
        body: str,
        data: dict[str, str] | None = None,
        *,
        until: datetime | None = None,
        once: str | None = None,
    ) -> None:
        """The shop's owner and everybody who works there: in their list on the shops' website, and in the browsers that they
        allowed to show notices."""
        for uid in await self._works_at(restaurant_id):
            await self.notify_user(
                uid,
                title,
                body,
                {**(data or {}), "restaurant_id": restaurant_id},
                kind=Notice.SHOP,
                until=until,
                once=once,
            )

    async def known_at(self, restaurant_id: str) -> list[str]:
        """Everybody who got a role at this shop or opened it on the shops' website."""
        there = await self.repos.store.query("users", where=[("works_at", "array_contains", restaurant_id)])
        return [str(person["uid"]) for person in there]

    async def _works_at(self, restaurant_id: str) -> list[str]:
        people: list[str] = []
        try:
            restaurant = await self.repos.restaurants.get(restaurant_id)
            if restaurant is not None and restaurant.owner_uid:
                people.append(restaurant.owner_uid)
            people += await self.known_at(restaurant_id)
            if self.sender is not None:  # those from before the list knew who works where
                browsers = await self.repos.push_devices.find(
                    where=[("shops", "array_contains", restaurant_id)]
                )
                people += [browser.uid for browser in browsers]
        except Exception:
            logger.exception(
                "shop's people not found", extra={"extra_fields": {"restaurant_id": restaurant_id}}
            )
        return list(dict.fromkeys(people))

    # --- the list in their account ----------------------------------------------------------------
    async def inbox(self, uid: str, app: PhoneApp | None = None) -> list[dict[str, Any]]:
        """What this person was told, the newest first; with `app` only what belongs there (a rider orders food too)."""
        found = await self.repos.notifications.find(
            where=[("recipient_uid", "==", uid), *_of_app(app)],
            order_by=[("created_at", "desc")],
            limit=MANY,  # more than are shown: some of our answers may belong to another app
        )
        return [n.model_dump(mode="json", include=INBOX) for n in found if _belongs(n, app)][:50]

    async def all_of(self, uid: str) -> list[dict[str, Any]]:
        """Everything this person was told and that we still keep, the newest first."""
        found = await self.repos.notifications.find(where=[("recipient_uid", "==", uid)])
        found.sort(key=lambda n: n.created_at, reverse=True)
        return [n.model_dump(mode="json", include=INBOX) for n in found]

    async def unread(self, uid: str, app: PhoneApp | None = None) -> int:
        return len(await self._unread(uid, app))

    async def _unread(self, uid: str, app: PhoneApp | None) -> list[Notification]:
        found = await self.repos.notifications.find(
            where=[("recipient_uid", "==", uid), ("read_at", "==", None), *_of_app(app)], limit=MANY
        )
        return [n for n in found if _belongs(n, app)]

    async def mark_read(
        self, uid: str, ids: Collection[str] | None = None, app: PhoneApp | None = None
    ) -> int:
        """These notices, or all of them, have been seen. Answers how many are left."""
        now = utcnow()

        async def seen(notes: Iterable[Notification]) -> None:
            await asyncio.gather(
                *(self.repos.notifications.update(n.id, {"read_at": now}) for n in notes if n.read_at is None)
            )

        if ids is not None:
            named = await self.repos.notifications.get_many(list(ids))
            await seen(n for n in named.values() if n.recipient_uid == uid)
        else:
            while found := await self._unread(uid, app):
                await seen(found)
        return await self.unread(uid, app)

    async def about_order(self, uid: str, order_id: str) -> list[dict[str, Any]]:
        """For the team: what this person was told about an order. The newest first."""
        latest = await self.repos.notifications.find(
            where=[("recipient_uid", "==", uid)], order_by=[("created_at", "desc")], limit=200
        )
        return [n.model_dump(mode="json", include=TOLD) for n in latest if n.data.get("order_id") == order_id]

    async def latest(self, uid: str, limit: int) -> list[dict[str, Any]]:
        """For the team: the last things this person was told."""
        found = await self.repos.notifications.find(
            where=[("recipient_uid", "==", uid)], order_by=[("created_at", "desc")], limit=limit
        )
        return [n.model_dump(mode="json", include=TOLD) for n in found]

    # --- phones -------------------------------------------------------------------------------
    async def phones(self, uid: str, apps: Iterable[PhoneApp]) -> list[PushDevice]:
        wanted = set(apps)
        return [p for p in await self.repos.push_devices.find(where=[("uid", "==", uid)]) if p.app in wanted]

    async def can_reach(self, uid: str, app: PhoneApp) -> bool:
        """Whether a notice can get to this person while the app is closed."""
        return self.sender is not None and bool(await self.phones(uid, (app,)))

    async def register_phone(
        self, uid: str, app: PhoneApp, platform: str, installation_id: str, shops: Iterable[str] = ()
    ) -> None:
        """The app says so at every start and sign-in, and when it comes back to the front. A phone belongs to whoever
        signed in on it last. `shops`: where the person works, for the shops' website."""
        key, now = phone_key(installation_id), utcnow()
        known = await self.repos.push_devices.get(key)
        await self.repos.push_devices.save(
            PushDevice(
                id=key,
                uid=uid,
                app=app,
                platform=platform,
                installation_id=installation_id,
                shops=sorted(shops),
                created_at=known.created_at if known is not None and known.uid == uid else now,
                seen_at=now,
            )
        )
        mine = sorted(await self.phones(uid, (app,)), key=lambda p: p.seen_at, reverse=True)
        for old in mine[MAX_PHONES:]:
            await self.repos.push_devices.delete(old.id)

    async def forget_phone(self, uid: str, installation_id: str) -> None:
        """Signing out. By then somebody else may have signed in on the phone: their record stays."""
        await self._forget(phone_key(installation_id), uid)

    async def _forget(self, phone_id: str, uid: str, seen_at: datetime | None = None) -> None:
        """Only while the phone is this person's and, with `seen_at`, its app has not been back since then."""
        path = self.repos.push_devices.path(phone_id)

        async def fn(tx: Any) -> None:
            doc = await tx.get(path)
            if doc is None:
                return
            phone = self.repos.push_devices.parse(doc)
            if phone.uid == uid and seen_at in (None, phone.seen_at):
                tx.delete(path)

        await self.repos.store.run_transaction(fn)

    def phone_problem(self, uid: str, app: PhoneApp, platform: str, reason: str) -> None:
        """Only the phone knows why Google gives it no address, and people do not notice what does not come."""
        log_event(
            logger,
            "phone cannot be told",
            logging.WARNING,
            uid=uid,
            app=app.value,
            platform=platform,
            reason=reason,
        )

    async def remember_shops(self, uid: str, shops: Iterable[str]) -> None:
        """They have opened the shops' website, which knows from their sign-in where they work."""
        now = sorted(shops)
        known = await self.repos.get_user(uid) or {}
        if (known.get("works_at") or []) != now:
            await self.repos.upsert_user(uid, {"works_at": now})

    async def works_only_at(self, uid: str, shops: Iterable[str]) -> None:
        """Somebody's roles have changed: news from the shops where they work now, and no more from the others."""
        still = set(shops)
        await self.remember_shops(uid, still)
        for browser in await self.phones(uid, (PhoneApp.SHOP,)):
            left = [shop for shop in browser.shops if shop in still]
            if not left:
                await self.repos.push_devices.delete(browser.id)
            elif left != browser.shops:
                await self.repos.push_devices.update(browser.id, {"shops": left})

    async def forget_phones(self, uid: str) -> int:
        """The account is being deleted."""
        mine = await self.repos.push_devices.find(where=[("uid", "==", uid)])
        for phone in mine:
            await self.repos.push_devices.delete(phone.id)
        return len(mine)

    # --- sending ------------------------------------------------------------------------------
    async def deliver(self, payload: dict[str, Any]) -> None:
        """The task behind a notice: {"note_id"} the first time; {"phones", "attempt"} too for the ones left. With a
        "way" it goes out by that one instead."""
        note = await self.repos.notifications.get(str(payload["note_id"]))
        way = Way(payload.get("way") or Way.APP)
        if note is None or note.kind is None or note.push_until is None:
            return  # the account was deleted meanwhile
        kind, now = Notice(note.kind), utcnow()
        # On a phone the newest news takes the place of the older. A text message or an e-mail stands by itself: that no
        # food is coming must reach people also when "Refund approved" is a second behind it.
        newest_only = way in (Way.APP, Way.WHATSAPP)
        if note.push_until <= now or (newest_only and await self._overtaken(note, kind)):
            log_event(logger, "notice skipped", note_id=note.id, kind=kind.value)
            return
        if way != Way.APP:
            await self._send_otherwise(note, way, int(payload.get("attempt") or 0))
            return
        if self.sender is None:
            return
        if kind in CAN_BE_QUIET and not (await self._choices(note.recipient_uid)).rewards:
            return
        rule, apps = RULES[kind], apps_for(kind, note.data)
        phones = await self.phones(note.recipient_uid, apps)
        if (left := payload.get("phones")) is not None:
            phones = [p for p in phones if p.id in left]
        if not phones:
            return
        message = PushMessage(
            title=note.title,
            body=note.body,
            data={**note.data, "kind": kind.value, "note_id": note.id},
            channel=rule.channel,
            urgent=rule.urgent,
            lifetime=note.push_until - now,
            tag=note.tag
            or note.id,  # the queue may run a task twice: the second copy takes the first one's place
            sound=rule.sound,
            in_browser=apps == (PhoneApp.SHOP,),
        )
        try:
            results = await self.sender.send(message, [p.installation_id for p in phones])
        except Exception:
            logger.exception("push failed", extra={"extra_fields": {"note_id": note.id}})
            results = [PushResult(PushOutcome.BUSY, "error")] * len(phones)
        try:  # from here on a mistake must not make the queue send the whole notice again
            await self._after(note, phones, results, int(payload.get("attempt") or 0))
        except Exception:
            logger.exception("push follow-up failed", extra={"extra_fields": {"note_id": note.id}})

    async def _after(
        self, note: Notification, phones: list[PushDevice], results: list[PushResult], attempt: int
    ) -> None:
        again: list[str] = []
        for phone, result in zip(phones, results, strict=True):
            if result.outcome == PushOutcome.GONE:
                await self._forget(phone.id, phone.uid, phone.seen_at)
            elif result.outcome == PushOutcome.BUSY:
                again.append(phone.id)
        failed = sorted({r.reason for r in results if r.outcome != PushOutcome.SENT})
        if any(r.outcome == PushOutcome.SENT for r in results):
            await self._claim(note.id, Way.APP)
        log_event(
            logger,
            "notice sent",
            logging.WARNING if any(r.outcome == PushOutcome.REFUSED for r in results) else logging.INFO,
            note_id=note.id,
            kind=note.kind,
            phones=len(phones),
            reached=sum(r.outcome == PushOutcome.SENT for r in results),
            failed=failed,
        )
        if again:
            await self._try_later(note, {"phones": again}, attempt)

    async def _try_later(self, note: Notification, task: dict[str, Any], attempt: int) -> None:
        if self.tasks is None or note.push_until is None or attempt >= len(RETRY_AFTER):
            return
        delay = RETRY_AFTER[attempt]
        if utcnow() + timedelta(seconds=delay) < note.push_until:
            await self.tasks.enqueue(
                TASK_SEND_NOTICE,
                {"note_id": note.id, **task, "attempt": attempt + 1},
                delay_seconds=delay,
            )

    # --- by text message, e-mail or WhatsApp --------------------------------------------------------
    async def _choices(self, uid: str) -> NoticeChoices:
        profile = await self.repos.customers.get(uid)
        return profile.notices if profile else NoticeChoices()

    async def _send_otherwise(self, note: Notification, way: Way, attempt: int) -> None:
        profile = await self.repos.customers.get(note.recipient_uid)
        wanted = (profile.notices if profile else NoticeChoices()).model_dump()[way.value]
        to = await self._address(note, way, profile) if wanted else None
        # A queue may run a task twice: whoever writes it down first sends it.
        if to is None or not await self._claim(note.id, way):
            return
        try:
            await self._send_to(to, way, note)
        except NotSent as error:
            await self._claim(note.id, way, undo=True)
            log_event(
                logger,
                "notice not sent",
                logging.WARNING,
                note_id=note.id,
                kind=note.kind,
                way=way.value,
                reason=error.reason,
            )
            if error.again:
                await self._try_later(note, {"way": way.value}, attempt)
            return
        log_event(logger, "notice sent", note_id=note.id, kind=note.kind, way=way.value)

    async def _send_to(self, to: str, way: Way, note: Notification) -> None:
        by = self.channels
        if way == Way.SMS and by.sms is not None:
            await by.sms.send(to, sms_text(note.title, note.body))
        elif way == Way.EMAIL and by.email is not None:
            await by.email.send(to, note.title, note.body, self._link(note.data))
        elif way == Way.WHATSAPP and by.whatsapp is not None:
            await by.whatsapp.send(to, note.title, note.body)
        else:
            raise NotSent("switched off", again=False)

    def _link(self, data: Mapping[str, str]) -> str | None:
        """The page an e-mail leads to. A rider's is in their app."""
        role = data.get("role")
        if role == PhoneApp.RIDER:
            return None
        if role == PhoneApp.SHOP:
            shop = data.get("restaurant_id")
            return f"{self.partner_url}/r/{shop}/help" if shop else f"{self.partner_url}/"
        return f"{self.web_url}{page_for(data)}"

    async def _address(self, note: Notification, way: Way, profile: CustomerProfile | None) -> str | None:
        """Where this person gets it, or None: they have the app, gave no number, or never confirmed their address."""
        uid = note.recipient_uid
        if way == Way.SMS:
            if self.sender is not None and await self.phones(
                uid, apps_for(Notice(note.kind or ""), note.data)
            ):
                return None
            return international(await self._number(note, profile))
        if way == Way.EMAIL:
            account = await self.identity.person(uid) if self.identity is not None else None
            return account["email"] if account and account["email_verified"] else None
        connected = await self.repos.store.get(f"whatsapp_accounts/{uid}")
        return str(connected["wa_id"]) if connected else None

    async def _number(self, note: Notification, profile: CustomerProfile | None) -> str | None:
        own = profile.phone if profile else None
        order = await self.repos.orders.get(note.data["order_id"]) if "order_id" in note.data else None
        if order is None or order.customer_id != note.recipient_uid:
            return own
        at_the_door = order.delivery_address.contact_phone if order.delivery_address else None
        own = own or order.customer_phone
        # While the rider is on the way: whoever receives it. They may have ordered for somebody else.
        return (at_the_door or own) if order.status in MOVING else (own or at_the_door)

    async def _claim(self, note_id: str, way: Way, *, undo: bool = False) -> bool:
        """Writes down that a notice went out this way. False when that was written down already."""
        path = self.repos.notifications.path(note_id)

        async def fn(tx: Any) -> bool:
            doc = await tx.get(path)
            if doc is None:
                return False
            sent = dict(doc.get("sent") or {})
            if undo:
                sent.pop(way.value, None)
            elif way.value in sent:
                return False
            else:
                sent[way.value] = utcnow()
            tx.update(path, to_doc({"sent": sent}))
            return True

        return bool(await self.repos.store.run_transaction(fn))

    async def _overtaken(self, note: Notification, kind: Notice) -> bool:
        """Old news: the offer was answered, or something newer about the same order went out. (Tasks may run late
        and in any order, and "Rider assigned" must not take the place of "Delivered".)"""
        if kind == Notice.JOB_OFFER:
            offer = await self.repos.assignments.get(note.data.get("assignment_id", ""))
            return offer is None or offer.status != AssignmentStatus.OFFERED
        if note.tag is None:
            return False
        same = await self.repos.notifications.find(
            where=[("recipient_uid", "==", note.recipient_uid), ("tag", "==", note.tag)]
        )
        return any(other.created_at > note.created_at for other in same)
