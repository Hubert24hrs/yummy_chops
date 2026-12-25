"""Telling people: a note in their inbox and a notice on the phones signed in to their account (ADR-0037).

`Notifier.notify_user` writes the note and leaves the sending to a task, so Google being slow or down never holds up
the order (or whatever the notice is about). The task sends it to the phones of that account, tries again only the ones
that could not be reached for a passing reason, and forgets a phone only when Google says it is gone."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import uuid
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, NamedTuple, Protocol

from ..domain.models import AssignmentStatus, Notification, PushDevice
from ..domain.notices import RULES, Notice, PhoneApp, tag_for
from ..errors import Conflict
from ..logging_setup import log_event
from ..repositories import Repositories
from .infra import TaskQueue

logger = logging.getLogger(__name__)

TASK_SEND_NOTICE = "/internal/tasks/send-notice"
#: Seconds until phones that could not be reached are tried again. (Google's library has already tried a few times by
#: then, and after "too many messages" Google asks for a minute at least.)
RETRY_AFTER = (60, 300)
#: Phones kept for one account in one app; past it the one not seen for longest goes.
MAX_PHONES = 5


def utcnow() -> datetime:
    return datetime.now(UTC)


TOLD = {"id", "title", "body", "created_at", "queued_at", "read_at"}  # what the team sees of a notice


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
    """Without a `sender` (local and test servers) notices only go to the inbox."""

    def __init__(
        self, repos: Repositories, *, tasks: TaskQueue | None = None, sender: PushSender | None = None
    ) -> None:
        self.repos = repos
        self.tasks = tasks
        self.sender = sender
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
    ) -> None:
        """`until`: when the news is out of date (a delivery offer); otherwise as long as its kind is worth sending.
        `once`: what the notice is about, for a sender that may run twice (events arrive at least once): a person is
        told of it a single time, also when the first run stopped half-way."""
        now = utcnow()
        for_phones = self.sender is not None and self.tasks is not None and bool(RULES[kind].apps)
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
            queued_at=None if for_phones else now,  # it is in the inbox: nothing is left to do
        )
        try:
            if not await self._save(note, once):
                return  # told already
            self.sent.append(note)
            if for_phones:
                await self._hand_over(note.id)
        except Exception:
            logger.exception("notification failed", extra={"extra_fields": {"uid": uid}})
        log_event(logger, "notification", uid=uid, title=title)

    async def _hand_over(self, note_id: str) -> None:
        assert self.tasks is not None
        await self.tasks.enqueue(TASK_SEND_NOTICE, {"note_id": note_id})
        await self.repos.notifications.update(note_id, {"queued_at": utcnow()})

    async def send_forgotten(self) -> int:
        """Repair (sweep job): notices that were written down but never handed over for sending, because the server
        stopped in between or the queue could not be reached. Old news is not sent any more (`push_until`)."""
        if self.sender is None or self.tasks is None:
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
            if note.push_until is not None and note.push_until > now:
                await self._hand_over(note.id)
                sent += 1
        return sent

    async def _save(self, note: Notification, once: str | None) -> bool:
        """Whether the notice still has to be sent."""
        try:
            await self.repos.notifications.create(note)
            return True
        except Conflict:
            # Without `once` the id is new, so it is there because the database repeated the write by itself. With it,
            # an earlier run saved the notice, and may have stopped before handing it over.
            saved = await self.repos.notifications.get(note.id) if once else note
            return saved is not None and saved.queued_at is None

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
        """The shop's owner, and everybody who works there and lets their browser show notices."""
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

    async def _works_at(self, restaurant_id: str) -> list[str]:
        people: list[str] = []
        try:
            restaurant = await self.repos.restaurants.get(restaurant_id)
            if restaurant is not None and restaurant.owner_uid:
                people.append(restaurant.owner_uid)
            if self.sender is not None:
                there = await self.repos.push_devices.find(where=[("shops", "array_contains", restaurant_id)])
                people += [browser.uid for browser in there]
        except Exception:
            logger.exception(
                "shop's people not found", extra={"extra_fields": {"restaurant_id": restaurant_id}}
            )
        return list(dict.fromkeys(people))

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

    async def works_only_at(self, uid: str, shops: Iterable[str]) -> None:
        """Somebody's roles have changed: no more news from a shop where they no longer work."""
        still = set(shops)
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
        """The task behind a notice: {"note_id"} the first time; {"phones", "attempt"} too for the ones left."""
        note = await self.repos.notifications.get(str(payload["note_id"]))
        if self.sender is None or note is None or note.kind is None or note.push_until is None:
            return  # nothing to send with, or the account was deleted meanwhile
        kind, now = Notice(note.kind), utcnow()
        if note.push_until <= now or await self._overtaken(note, kind):
            log_event(logger, "notice skipped", note_id=note.id, kind=kind.value)
            return
        rule = RULES[kind]
        phones = await self.phones(note.recipient_uid, rule.apps)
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
            in_browser=rule.apps == (PhoneApp.SHOP,),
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
        if not again or self.tasks is None or note.push_until is None or attempt >= len(RETRY_AFTER):
            return
        delay = RETRY_AFTER[attempt]
        if utcnow() + timedelta(seconds=delay) < note.push_until:
            await self.tasks.enqueue(
                TASK_SEND_NOTICE,
                {"note_id": note.id, "phones": again, "attempt": attempt + 1},
                delay_seconds=delay,
            )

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
