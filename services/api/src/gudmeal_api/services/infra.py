"""Infrastructure ports and adapters: event bus, task queue, identity administration."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

logger = logging.getLogger(__name__)

EventHandler = Callable[[dict[str, Any]], Awaitable[None]]
TaskHandler = Callable[[dict[str, Any]], Awaitable[None]]


# ------------------------------------------------------------------------------------------------
# Events
# ------------------------------------------------------------------------------------------------


class EventHandlers:
    def __init__(self) -> None:
        self._handlers: dict[str, list[EventHandler]] = defaultdict(list)

    def on(self, topic: str, handler: EventHandler) -> None:
        self._handlers[topic].append(handler)

    async def dispatch(self, topic: str, payload: dict[str, Any]) -> None:
        for handler in self._handlers.get(topic, []):
            await handler(payload)


class EventBus(Protocol):
    async def publish(self, topic: str, payload: dict[str, Any]) -> None: ...


class InProcessEventBus:
    """Delivers events synchronously to local handlers (local dev and tests)."""

    def __init__(self, handlers: EventHandlers) -> None:
        self.handlers = handlers
        self.published: list[tuple[str, dict[str, Any]]] = []

    async def publish(self, topic: str, payload: dict[str, Any]) -> None:
        self.published.append((topic, payload))
        await self.handlers.dispatch(topic, payload)


class PubSubEventBus:
    """Publishes to one Pub/Sub topic; the event name travels in the `event` attribute. (Not `topic`: that is the
    name of the publisher's own first argument, so `publish(path, data, topic=...)` fails.)"""

    def __init__(self, project_id: str, topic_id: str, publisher: Any = None) -> None:
        if publisher is None:
            from google.cloud import pubsub_v1

            publisher = pubsub_v1.PublisherClient()
        self._publisher = publisher
        self._topic_path = self._publisher.topic_path(project_id, topic_id)

    async def publish(self, topic: str, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, default=str).encode()
        future = self._publisher.publish(self._topic_path, data, event=topic)
        await asyncio.to_thread(future.result, 30)


def decode_pubsub_push(body: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    message = body.get("message") or {}
    attributes = message.get("attributes") or {}
    topic = attributes.get("event") or attributes.get(
        "topic", ""
    )  # "topic": messages published before the fix
    payload = json.loads(base64.b64decode(message.get("data") or b"e30=") or b"{}")
    return topic, payload


class Emitter:
    """Publishes events whose source of truth is Firestore. Failures are logged; sweeper jobs reconcile."""

    def __init__(self, bus: EventBus) -> None:
        self.bus = bus

    async def emit(self, topic: str, payload: dict[str, Any]) -> None:
        try:
            await self.bus.publish(topic, {**payload, "emitted_at": datetime.now(UTC).isoformat()})
        except Exception:
            logger.exception("event handler failed", extra={"extra_fields": {"topic": topic}})


# ------------------------------------------------------------------------------------------------
# Tasks (timers)
# ------------------------------------------------------------------------------------------------


class TaskQueue(Protocol):
    async def enqueue(self, path: str, payload: dict[str, Any], *, delay_seconds: int = 0) -> None: ...


class TaskRouter:
    def __init__(self) -> None:
        self.routes: dict[str, TaskHandler] = {}

    def route(self, path: str, handler: TaskHandler) -> None:
        self.routes[path] = handler

    async def run(self, path: str, payload: dict[str, Any]) -> None:
        handler = self.routes.get(path)
        if handler is None:
            raise KeyError(f"No task handler for {path}")
        await handler(payload)


class InProcessTaskQueue:
    def __init__(self, router: TaskRouter) -> None:
        self.router = router
        self._tasks: set[asyncio.Task[None]] = set()

    async def enqueue(self, path: str, payload: dict[str, Any], *, delay_seconds: int = 0) -> None:
        task = asyncio.create_task(self._run(path, payload, delay_seconds))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run(self, path: str, payload: dict[str, Any], delay: int) -> None:
        await asyncio.sleep(delay)
        try:
            await self.router.run(path, payload)
        except Exception:
            logger.exception("in-process task failed", extra={"extra_fields": {"path": path}})


class RecordingTaskQueue:
    """Test double: records tasks; `run_due()` executes them deterministically."""

    def __init__(self, router: TaskRouter) -> None:
        self.router = router
        self.tasks: list[tuple[str, dict[str, Any], int]] = []

    async def enqueue(self, path: str, payload: dict[str, Any], *, delay_seconds: int = 0) -> None:
        self.tasks.append((path, payload, delay_seconds))

    async def run_all(self, path: str | None = None) -> int:
        pending = [t for t in self.tasks if path is None or t[0] == path]
        self.tasks = [t for t in self.tasks if t not in pending]
        for p, payload, _ in pending:
            await self.router.run(p, payload)
        return len(pending)


class CloudTasksQueue:
    def __init__(
        self,
        *,
        project_id: str,
        location: str,
        queue: str,
        base_url: str,
        service_account: str,
        audience: str,
    ) -> None:
        from google.cloud import tasks_v2

        self._tasks_v2 = tasks_v2
        self._client = tasks_v2.CloudTasksAsyncClient()
        self._parent = self._client.queue_path(project_id, location, queue)
        self._base = base_url.rstrip("/")
        self._sa = service_account
        self._audience = audience

    async def enqueue(self, path: str, payload: dict[str, Any], *, delay_seconds: int = 0) -> None:
        from google.protobuf import timestamp_pb2

        schedule = timestamp_pb2.Timestamp()
        schedule.FromDatetime(datetime.now(UTC) + timedelta(seconds=delay_seconds))
        task = {
            "http_request": {
                "http_method": self._tasks_v2.HttpMethod.POST,
                "url": f"{self._base}{path}",
                "headers": {"Content-Type": "application/json"},
                "body": json.dumps(payload, default=str).encode(),
                "oidc_token": {"service_account_email": self._sa, "audience": self._audience},
            },
            "schedule_time": schedule,
        }
        await self._client.create_task(parent=self._parent, task=task)


# ------------------------------------------------------------------------------------------------
# Identity administration (custom claims)
# ------------------------------------------------------------------------------------------------


class IdentityAdmin(Protocol):
    async def set_claims(self, uid: str, roles: list[str], restaurant_roles: dict[str, str]) -> None: ...
    async def get_claims(self, uid: str) -> dict[str, Any]: ...
    async def lookup(self, uid: str) -> dict[str, Any]: ...
    async def person(self, uid: str) -> dict[str, Any] | None: ...
    async def person_by_email(self, email: str) -> dict[str, Any] | None: ...
    async def delete_user(self, uid: str) -> None: ...


class FirebaseIdentityAdmin:
    def __init__(self, app: Any) -> None:
        self._app = app

    async def set_claims(self, uid: str, roles: list[str], restaurant_roles: dict[str, str]) -> None:
        from firebase_admin import auth

        before = await self.get_claims(uid)
        await asyncio.to_thread(
            auth.set_custom_user_claims,
            uid,
            {"roles": sorted(set(roles)), "restaurant_roles": restaurant_roles},
            app=self._app,
        )
        # A role taken away must stop working now, so that person signs in again. A role given (a rider
        # applicant, a new branch) only needs the app to refresh its token, which the apps do themselves.
        old_roles = set(before.get("roles") or []) if isinstance(before.get("roles"), list) else set()
        old_shops = before.get("restaurant_roles") if isinstance(before.get("restaurant_roles"), dict) else {}
        removed = bool(old_roles - set(roles)) or any(
            restaurant_roles.get(rid) != role for rid, role in old_shops.items()
        )
        if removed:
            await asyncio.to_thread(auth.revoke_refresh_tokens, uid, app=self._app)

    async def get_claims(self, uid: str) -> dict[str, Any]:
        from firebase_admin import auth

        try:
            user = await asyncio.to_thread(auth.get_user, uid, app=self._app)
        except auth.UserNotFoundError:
            return {}  # the account is gone, and its roles with it
        return dict(user.custom_claims or {})

    async def lookup(self, uid: str) -> dict[str, Any]:
        from firebase_admin import auth

        user = await asyncio.to_thread(auth.get_user, uid, app=self._app)
        return {
            "uid": user.uid,
            "email": user.email,
            "phone": user.phone_number,
            "name": user.display_name,
            "disabled": user.disabled,
        }

    async def person(self, uid: str) -> dict[str, Any] | None:
        """Somebody's account with their roles, for the team's page; None when it is gone."""
        from firebase_admin import auth

        return await self._person(auth.get_user, uid)

    async def person_by_email(self, email: str) -> dict[str, Any] | None:
        from firebase_admin import auth

        return await self._person(auth.get_user_by_email, email)

    async def _person(self, look: Callable[..., Any], key: str) -> dict[str, Any] | None:
        from firebase_admin import auth

        try:
            user = await asyncio.to_thread(look, key, app=self._app)
        except (auth.UserNotFoundError, ValueError):  # ValueError: not an address at all
            return None
        return person_view(
            {
                "uid": user.uid,
                "email": user.email,
                "email_verified": user.email_verified,
                "phone": user.phone_number,
                "name": user.display_name,
                "disabled": user.disabled,
            },
            user.custom_claims or {},
        )

    async def delete_user(self, uid: str) -> None:
        """Remove the sign-in account (the person deleted their account). Already gone counts as done, so a retry
        after a failure part-way through finishes the job. Works against the Auth emulator too."""
        from firebase_admin import auth

        try:
            await asyncio.to_thread(auth.delete_user, uid, app=self._app)
        except auth.UserNotFoundError:
            return


def person_view(account: dict[str, Any], claims: dict[str, Any]) -> dict[str, Any]:
    roles, shops = claims.get("roles"), claims.get("restaurant_roles")
    return {
        "uid": account["uid"],
        "name": account.get("name"),
        "email": account.get("email"),
        # Until then anybody may have typed the address: such an account must not get a role.
        "email_verified": bool(account.get("email_verified")),
        "phone": account.get("phone"),
        "disabled": bool(account.get("disabled")),
        "roles": sorted(roles) if isinstance(roles, list) else [],
        "restaurant_roles": dict(shops) if isinstance(shops, dict) else {},
    }


class MemoryIdentityAdmin:
    def __init__(self) -> None:
        self.claims: dict[str, dict[str, Any]] = {}
        self.users: dict[str, dict[str, Any]] = {}
        self.deleted: list[str] = []

    async def set_claims(self, uid: str, roles: list[str], restaurant_roles: dict[str, str]) -> None:
        self.claims[uid] = {"roles": sorted(set(roles)), "restaurant_roles": dict(restaurant_roles)}

    async def get_claims(self, uid: str) -> dict[str, Any]:
        return dict(self.claims.get(uid, {}))

    async def lookup(self, uid: str) -> dict[str, Any]:
        return self.users.get(uid, {"uid": uid})

    async def person(self, uid: str) -> dict[str, Any] | None:
        if uid not in self.users and uid not in self.claims:
            return None
        return person_view({"uid": uid, **self.users.get(uid, {})}, self.claims.get(uid, {}))

    async def person_by_email(self, email: str) -> dict[str, Any] | None:
        uid = next((uid for uid, user in self.users.items() if user.get("email") == email), None)
        return await self.person(uid) if uid else None

    async def delete_user(self, uid: str) -> None:
        self.claims.pop(uid, None)
        self.users.pop(uid, None)
        self.deleted.append(uid)
