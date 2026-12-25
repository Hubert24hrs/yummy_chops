"""Firebase ID token and App Check verification."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Protocol

import firebase_admin
from firebase_admin import app_check, auth

from ..errors import PermissionDenied, Unauthenticated
from ..logging_setup import log_event
from .rbac import RESTAURANT_ROLE_NAMES, Principal, Role

logger = logging.getLogger(__name__)


def refused(reason: str, message: str) -> Unauthenticated:
    """A refused sign-in, logged with the reason (never the token or the account): the request log shows only
    the 401, so a phone that went on asking with an ended session could not be explained (23 Dec 2026: another
    tool reset the rider's password seconds after they signed in)."""
    log_event(logger, "sign-in refused", reason=reason)
    return Unauthenticated(message)


class TokenVerifier(Protocol):
    async def verify(self, token: str) -> Principal: ...


class AppCheckVerifier(Protocol):
    async def verify(self, token: str) -> None: ...


def principal_from_claims(claims: dict[str, Any], token: str | None = None) -> Principal:
    raw_roles = claims.get("roles")
    if not isinstance(raw_roles, list | tuple):
        raw_roles = []  # roles are set as a list (scripts, the Command Centre); anything else counts as none
    roles = {r for r in raw_roles if isinstance(r, str) and r in {x.value for x in Role}}
    roles.add(Role.CUSTOMER.value)  # every signed-in user can order food
    raw_restaurants = claims.get("restaurant_roles") or {}
    restaurant_roles = (
        {
            str(rid): str(role)
            for rid, role in raw_restaurants.items()
            if isinstance(rid, str) and role in RESTAURANT_ROLE_NAMES
        }
        if isinstance(raw_restaurants, dict)
        else {}
    )
    return Principal(
        uid=str(claims.get("uid") or claims.get("sub") or claims.get("user_id")),
        roles=frozenset(roles),
        restaurant_roles=restaurant_roles,
        email=claims.get("email"),
        phone=claims.get("phone_number"),
        name=claims.get("name"),
        email_verified=bool(claims.get("email_verified")),
        token=token,
    )


def get_firebase_app(project_id: str) -> firebase_admin.App:
    try:
        return firebase_admin.get_app()
    except ValueError:
        # Uses Application Default Credentials on Cloud Run; FIREBASE_AUTH_EMULATOR_HOST locally.
        # httpTimeout: the library's own two minutes per request is longer than a request to this server may take.
        return firebase_admin.initialize_app(options={"projectId": project_id, "httpTimeout": 15})


class FirebaseTokenVerifier:
    def __init__(self, app: firebase_admin.App, *, check_revoked: bool = True) -> None:
        self._app = app
        self._check_revoked = check_revoked

    async def verify(self, token: str) -> Principal:
        try:
            claims = await asyncio.to_thread(
                auth.verify_id_token, token, app=self._app, check_revoked=self._check_revoked
            )
        except auth.RevokedIdTokenError as exc:
            # The password was changed, or a role taken away, after this token was made.
            raise refused("session_revoked", "Session revoked; please sign in again") from exc
        except auth.UserDisabledError as exc:
            log_event(logger, "sign-in refused", reason="account_disabled")
            raise PermissionDenied("This account is disabled") from exc
        except auth.UserNotFoundError as exc:
            # Deleted while this token was still valid (checking for revocation looks the account up): a sign-in
            # matter, not a server failure (it was a 500).
            raise refused("account_deleted", "This account no longer exists; please sign in again") from exc
        except auth.ExpiredIdTokenError as exc:
            raise refused("token_expired", "Invalid or expired ID token") from exc
        except (auth.InvalidIdTokenError, ValueError) as exc:
            raise refused("token_invalid", "Invalid or expired ID token") from exc
        except auth.CertificateFetchError as exc:
            logger.exception("Could not fetch Firebase certificates")
            raise refused("certificates_unavailable", "Unable to verify credentials right now") from exc
        return principal_from_claims(claims, token)


class FirebaseAppCheckVerifier:
    def __init__(self, app: firebase_admin.App) -> None:
        self._app = app

    async def verify(self, token: str) -> None:
        try:
            await asyncio.to_thread(app_check.verify_token, token, app=self._app)
        except Exception as exc:  # the SDK raises ValueError/jwt errors for invalid tokens
            raise refused("app_check_invalid", "Invalid App Check token") from exc


class StaticTokenVerifier:
    """Test double: maps opaque tokens to principals."""

    def __init__(self, principals: dict[str, Principal] | None = None) -> None:
        self.principals = dict(principals or {})

    async def verify(self, token: str) -> Principal:
        principal = self.principals.get(token)
        if principal is None:
            raise refused("token_invalid", "Invalid or expired ID token")
        return Principal(
            uid=principal.uid,
            roles=principal.roles,
            restaurant_roles=principal.restaurant_roles,
            email=principal.email,
            phone=principal.phone,
            name=principal.name,
            email_verified=principal.email_verified,
            token=token,
        )
