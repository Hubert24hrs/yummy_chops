"""Staff roles on a real Firebase project: the first administrator of production, and everyone else on the team.

The Command Centre lets in only people with a staff role. So the owner's own account becomes the first administrator with
this script. Everyone else gets their role from that administrator, on the Command Centre's Team page, or with this script too.

The person first makes an account at https://yummy247.com with "Continue with Google", or with an email and password
followed by "Forgot password?" once: both prove that the address is theirs, and this script refuses one that is not
proven (someone else may have signed up with it). After the change they sign out and in again.

Usage (from the repository root; needs `gcloud` signed in as an owner of the project):
    services/api/.venv/Scripts/python services/api/scripts/staff_roles.py <project> <email>              # show the roles
    services/api/.venv/Scripts/python services/api/scripts/staff_roles.py <project> <email> super_admin  # give a role
    services/api/.venv/Scripts/python services/api/scripts/staff_roles.py <project> <email> none         # take them away

Roles: super_admin (everything), operations_manager, finance_manager, support_agent, marketing_manager, hub_agent.
Several can be given at once; they replace the staff roles the person had. What the person is as a rider or on a shop's
team stays as it is.
"""

from __future__ import annotations

import json
import sys
import time
from typing import Any

from online_accounts import access_token, call

from gudmeal_api.security.rbac import STAFF_ROLES

STAFF = {r.value for r in STAFF_ROLES}


def new_claims(user: dict[str, Any], staff_roles: list[str]) -> dict[str, Any]:
    """The person's sign-in roles with these staff roles instead of the ones they had."""
    unknown = set(staff_roles) - STAFF
    if unknown:
        raise SystemExit(
            f"Not a staff role: {', '.join(sorted(unknown))}. Choose from {', '.join(sorted(STAFF))}."
        )
    claims = json.loads(user.get("customAttributes") or "{}")
    others = [r for r in claims.get("roles") or [] if r not in STAFF]
    return {
        **claims,
        "roles": sorted({*others, *staff_roles}),
        "restaurant_roles": claims.get("restaurant_roles") or {},
    }


def find(project: str, token: str, email: str) -> dict[str, Any]:
    users = call(project, token, "accounts:lookup", {"email": [email]}).get("users") or []
    if not users:
        raise SystemExit(
            f"Nobody has an account with {email} on {project}. They sign up at https://yummy247.com first."
        )
    return users[0]


def main(args: list[str]) -> None:
    if len(args) < 2:
        raise SystemExit(__doc__)
    project, email, wanted = args[0], args[1].strip().lower(), args[2:]
    token = access_token()
    user = find(project, token, email)
    before = json.loads(user.get("customAttributes") or "{}").get("roles") or []
    proven = bool(user.get("emailVerified"))
    print(
        f"{email} on {project}: {user.get('displayName') or 'no name'}, roles: {', '.join(before) or 'customer'}"
    )
    if not wanted:
        return
    roles = [] if wanted == ["none"] else wanted
    claims = new_claims(user, roles)
    if roles and not proven:
        raise SystemExit(
            "Refused: this address is not proven to be theirs. They use Forgot password on the sign-in page once "
            "(or Continue with Google), and then this works."
        )
    print(f"New roles: {', '.join(claims['roles']) or 'customer'}")
    if input(f"Type {project} to confirm: ").strip() != project:
        raise SystemExit("Nothing changed.")
    change: dict[str, Any] = {"localId": user["localId"], "customAttributes": json.dumps(claims)}
    if set(before) - set(claims["roles"]):
        change["validSince"] = str(
            int(time.time())
        )  # a role taken away stops working now: signed out everywhere
    call(project, token, "accounts:update", change)
    print("Done. They sign out and in again for it to count.")


if __name__ == "__main__":
    main(sys.argv[1:])
