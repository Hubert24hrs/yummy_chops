"""scripts/staff_roles.py: the owner's own account becomes the first administrator of production."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import staff_roles

EMAIL = "person@example.com"


@pytest.fixture
def firebase(monkeypatch):
    """One account on a pretend project, and what the script sends to it."""
    user = {"localId": "u1", "email": EMAIL, "displayName": "Ada", "emailVerified": True}
    sent: list[dict] = []

    def call(project, token, path, body):
        assert (project, token) == ("a-project", "token")
        if path == "accounts:lookup":
            return {"users": [user]} if body == {"email": [EMAIL]} else {}
        sent.append(body)
        return {}

    monkeypatch.setattr(staff_roles, "access_token", lambda: "token")
    monkeypatch.setattr(staff_roles, "call", call)
    monkeypatch.setattr("builtins.input", lambda _question: "a-project")
    return user, sent


def test_the_owner_becomes_the_administrator_and_keeps_the_rest(firebase):
    user, sent = firebase
    user["customAttributes"] = json.dumps(
        {"roles": ["restaurant_owner"], "restaurant_roles": {"r1": "owner"}}
    )
    staff_roles.main(["a-project", EMAIL, "super_admin"])
    [change] = sent
    assert change["localId"] == "u1" and "validSince" not in change
    assert json.loads(change["customAttributes"]) == {
        "roles": ["restaurant_owner", "super_admin"],
        "restaurant_roles": {"r1": "owner"},
    }


def test_a_role_taken_away_signs_the_person_out(firebase):
    user, sent = firebase
    user["customAttributes"] = json.dumps({"roles": ["finance_manager", "rider"]})
    staff_roles.main(["a-project", EMAIL, "none"])
    [change] = sent
    assert json.loads(change["customAttributes"])["roles"] == ["rider"] and int(change["validSince"]) > 0


@pytest.mark.parametrize(
    ("args", "answer", "says"),
    [
        ([EMAIL, "boss"], "a-project", "Not a staff role"),
        ([EMAIL, "super_admin"], "another-project", "Nothing changed"),
        (["nobody@example.com", "super_admin"], "a-project", "Nobody has an account"),
    ],
)
def test_nothing_changes_on_a_mistake(firebase, monkeypatch, args, answer, says):
    monkeypatch.setattr("builtins.input", lambda _question: answer)
    with pytest.raises(SystemExit, match=says):
        staff_roles.main(["a-project", *args])
    assert firebase[1] == []


def test_an_address_nobody_proved_gets_no_role(firebase, capsys):
    """Anyone can sign up with someone else's address; only its owner can receive the mail."""
    firebase[0]["emailVerified"] = False
    with pytest.raises(SystemExit, match="not proven"):
        staff_roles.main(["a-project", EMAIL, "super_admin"])
    assert firebase[1] == []
    staff_roles.main(["a-project", EMAIL])  # looking is fine
    assert "roles: customer" in capsys.readouterr().out
