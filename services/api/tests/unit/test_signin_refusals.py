"""Why the API refused a sign-in, said once in the log (23 Dec 2026).

A rider's phone was refused 271 times in 7 minutes and the request log only showed "401": the reason (another tool
had reset the rider's password seconds after they signed in, which ends every session of that account) had to be
dug out of Firebase. Each refusal now logs its reason, never the token or the account.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from firebase_admin import auth as fb_auth

from gudmeal_api.errors import PermissionDenied, Unauthenticated
from gudmeal_api.security.auth import FirebaseTokenVerifier
from gudmeal_api.services.infra import FirebaseIdentityAdmin


def _reasons(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        r.extra_fields["reason"]  # type: ignore[attr-defined]
        for r in caplog.records
        if r.getMessage() == "sign-in refused"
    ]


@pytest.mark.parametrize(
    ("error", "reason", "message"),
    [
        (fb_auth.RevokedIdTokenError("revoked"), "session_revoked", "Session revoked; please sign in again"),
        (fb_auth.ExpiredIdTokenError("expired", None), "token_expired", "Invalid or expired ID token"),
        (fb_auth.InvalidIdTokenError("bad"), "token_invalid", "Invalid or expired ID token"),
        (ValueError("not a token"), "token_invalid", "Invalid or expired ID token"),
        (
            fb_auth.UserNotFoundError("deleted"),
            "account_deleted",
            "This account no longer exists; please sign in again",
        ),
        (
            fb_auth.CertificateFetchError("no keys", None),
            "certificates_unavailable",
            "Unable to verify credentials right now",
        ),
    ],
)
async def test_each_refusal_is_a_401_with_its_reason_in_the_log(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    reason: str,
    message: str,
) -> None:
    def verify_id_token(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise error

    monkeypatch.setattr(fb_auth, "verify_id_token", verify_id_token)
    caplog.set_level(logging.INFO, logger="gudmeal_api")
    with pytest.raises(Unauthenticated) as refused:
        await FirebaseTokenVerifier(object()).verify("secret-token-value")  # type: ignore[arg-type]
    assert str(refused.value) == message
    assert _reasons(caplog) == [reason]
    assert "secret-token-value" not in caplog.text, "the token never goes into the log"


async def test_a_switched_off_account_is_a_403_with_its_reason(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def verify_id_token(*_args: object, **_kwargs: object) -> dict[str, object]:
        raise fb_auth.UserDisabledError("disabled")

    monkeypatch.setattr(fb_auth, "verify_id_token", verify_id_token)
    caplog.set_level(logging.INFO, logger="gudmeal_api")
    with pytest.raises(PermissionDenied):
        await FirebaseTokenVerifier(object()).verify("t")  # type: ignore[arg-type]
    assert _reasons(caplog) == ["account_disabled"]


async def test_no_token_and_a_wrong_token_are_logged_too(client, caplog: pytest.LogCaptureFixture) -> None:  # type: ignore[no-untyped-def]
    caplog.set_level(logging.INFO, logger="gudmeal_api")
    assert (await client.get("/v1/me")).status_code == 401
    assert (await client.get("/v1/me", headers={"Authorization": "Bearer nope"})).status_code == 401
    assert _reasons(caplog) == ["no_token", "token_invalid"]


JOLLOF, MAMA = "r-jollof-junction", "r-mama-basira"


@pytest.mark.parametrize(
    ("roles", "shops", "signed_out"),
    [
        (["customer", "restaurant_staff"], {JOLLOF: "staff"}, False),  # nothing changed
        (["customer", "restaurant_staff", "rider"], {JOLLOF: "staff", MAMA: "manager"}, False),  # only more
        (["customer"], {}, True),  # they don't work there any more
        (["customer", "restaurant_staff"], {MAMA: "staff"}, True),  # another shop
        (["customer", "restaurant_staff"], {JOLLOF: "manager"}, True),  # something else at the same shop
        (["restaurant_staff"], {JOLLOF: "staff"}, True),
    ],
)
async def test_whoever_loses_a_role_signs_in_again(
    monkeypatch: pytest.MonkeyPatch, roles: list[str], shops: dict[str, str], signed_out: bool
) -> None:
    had = {"roles": ["customer", "restaurant_staff"], "restaurant_roles": {JOLLOF: "staff"}}
    now: dict[str, object] = {}
    ended: list[str] = []
    monkeypatch.setattr(fb_auth, "get_user", lambda uid, app: SimpleNamespace(custom_claims=had))
    monkeypatch.setattr(fb_auth, "set_custom_user_claims", lambda uid, claims, app: now.update(claims))
    monkeypatch.setattr(fb_auth, "revoke_refresh_tokens", lambda uid, app: ended.append(uid))
    await FirebaseIdentityAdmin(object()).set_claims("ada", roles, shops)
    assert now == {"roles": sorted(roles), "restaurant_roles": shops}
    assert ended == (["ada"] if signed_out else [])
