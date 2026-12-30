"""End-to-end check of a running local stack: every customer journey, the shop, riders, hubs and admin.

Start the stack first (`node scripts/dev.mjs auth`, `node scripts/dev.mjs api`, `node scripts/dev.mjs agents`),
then run it with the API's virtualenv:

    services/api/.venv/Scripts/python services/api/scripts/e2e_local.py        # Windows
    services/api/.venv/bin/python services/api/scripts/e2e_local.py            # macOS / Linux
    ... e2e_local.py food_delivery_card parcel_bike_delivery                   # only some journeys

It talks to the API over HTTP with real Firebase **Auth emulator** tokens (the emulator-only demo accounts from
seed_auth_emulator.py; it adds demo riders 2-4 and a beauty-shop owner to the emulator), pays through the local
payment sandbox and prints PASS/FAIL for every step. It refuses to run against anything but a local or private
address, and never touches a real Firebase project or payment provider.
"""

from __future__ import annotations

import base64
import contextlib
import ipaddress
import os
import re
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

API = os.environ.get("E2E_API_URL", "http://127.0.0.1:8000").rstrip("/")
AGENTS = os.environ.get("E2E_AGENTS_URL", "http://127.0.0.1:8100").rstrip("/")
EMULATOR = os.environ.get("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
PROJECT = os.environ.get("FIREBASE_PROJECT_ID", "demo-gudmeal")
PASSWORD = os.environ.get("DEMO_USER_PASSWORD", "gudmeal-demo-123")


def _local_only(url: str) -> None:
    host = urlparse(url).hostname or ""
    if host == "localhost":
        return
    try:
        if ipaddress.ip_address(host).is_private or ipaddress.ip_address(host).is_loopback:
            return
    except ValueError:
        pass
    sys.exit(f"Refusing to run against {url}: this check only targets a local stack.")


for _url in (API, AGENTS, f"http://{EMULATOR}"):
    _local_only(_url)

EMAILS = {
    "customer": "customer@yummychops.test",
    "friend": "friend@yummychops.test",
    "owner": "owner@yummychops.test",
    "kitchen": "kitchen@yummychops.test",
    "rider1": "rider@yummychops.test",
    "rider2": "rider2@yummychops.test",
    "rider3": "rider3@yummychops.test",
    "rider4": "rider4@yummychops.test",
    "support": "support@yummychops.test",
    "finance": "finance@yummychops.test",
    "hub": "hub@yummychops.test",
    "admin": "admin@yummychops.test",
    "beauty": "beauty@yummychops.test",
}
RIDERS = {
    "rider1": "demo-rider-1",
    "rider2": "demo-rider-2",
    "rider3": "demo-rider-3",
    "rider4": "demo-rider-4",
}
JJ = "r-jollof-junction"
LEKKI = {"lat": 6.4410, "lng": 3.4600}
ADDRESS = {
    "label": "Home",
    "line1": "5 Bisola Durosinmi-Etti Drive",
    "area": "Lekki Phase 1",
    "location": LEKKI,
    "contact_phone": "+2348011111111",
}
JJ_LINES = [
    {
        "item_id": "jj-party-jollof",
        "quantity": 2,
        "selections": [{"group_id": "r-jollof-junction-protein", "choice_ids": ["chicken"]}],
    },
    {"item_id": "r-jollof-junction-drink-0", "quantity": 2},
]
PICKUP = {
    "name": "Ada Obi",
    "phone": "+2348022222222",
    "line1": "5 Bisola Durosinmi-Etti Drive",
    "area": "Lekki Phase 1",
    "location": LEKKI,
}
DROPOFF_VI = {
    "name": "Tunde Bello",
    "phone": "+2348033333333",
    "line1": "7 Ajose Adeogun Street",
    "area": "Victoria Island",
    "instructions": "Call on arrival",
    "location": {"lat": 6.4281, "lng": 3.4219},
}
WAYBILL_SENDER = {
    "name": "Ada Obi",
    "phone": "+2348022222222",
    "line1": "5 Bisola Durosinmi-Etti Drive",
    "area": "Lekki Phase 1",
    "location": LEKKI,
}
WAYBILL_RECIPIENT = {
    "name": "Chika Eze",
    "phone": "+2348066666666",
    "line1": "21 Nike Lake Road",
    "area": "Independence Layout",
    "location": {"lat": 6.4473, "lng": 7.5214},
}

client = httpx.Client(timeout=60, follow_redirects=False)
TOKENS: dict[str, str] = {}
STATE: dict[str, Any] = {}
RESULTS: list[tuple[str, str, bool, str]] = []
CURRENT = [""]
FLOWS: list[Callable[[], None]] = []


class Fail(Exception):
    pass


# --------------------------------------------------------------------------------------------- plumbing
def token(who: str) -> str:
    if who not in TOKENS:
        r = httpx.post(
            f"http://{EMULATOR}/identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=demo-key",
            json={"email": EMAILS[who], "password": PASSWORD, "returnSecureToken": True},
            timeout=20,
        )
        if r.status_code != 200:
            raise Fail(f"cannot sign in {EMAILS[who]} on the Auth emulator: {r.text[:200]}")
        TOKENS[who] = r.json()["idToken"]
    return TOKENS[who]


def call(
    method: str,
    path: str,
    who: str | None = None,
    body: Any = None,
    *,
    expect: int | tuple[int, ...] = (200, 201, 204),
    idem: bool = False,
    params: dict[str, Any] | None = None,
) -> Any:
    headers = {}
    if who:
        headers["Authorization"] = f"Bearer {token(who)}"
    if idem:
        headers["Idempotency-Key"] = uuid.uuid4().hex
    url = path if path.startswith("http") else API + path
    r = client.request(method, url, headers=headers, json=body, params=params)
    if r.status_code == 429 and 429 not in (expect if isinstance(expect, tuple) else (expect,)):
        wait = float(r.json().get("error", {}).get("details", {}).get("retry_after_seconds", 30))
        print(f"    (rate limited; waiting {wait:.0f}s as the API asks)", flush=True)
        time.sleep(min(wait, 90) + 1)
        r = client.request(method, url, headers=headers, json=body, params=params)
    allowed = expect if isinstance(expect, tuple) else (expect,)
    if r.status_code not in allowed:
        raise Fail(f"{method} {path} as {who or 'anonymous'} -> {r.status_code}: {r.text[:500]}")
    if r.content and "json" in r.headers.get("content-type", ""):
        return r.json()
    return r if r.content else {}


ALL_DAY = {"open": "00:00", "close": "23:59"}


def open_all_day(shop: str, owner: str) -> None:
    """Shops keep real opening hours (Lagos time). For a night-time run, open the test shops all day and put the
    real hours back at the end (restore_hours)."""
    hours = call("GET", f"/v1/restaurants/{shop}").get("opening_hours")
    if not hours or shop in STATE.setdefault("hours", {}):
        return
    STATE["hours"][shop] = (owner, hours)
    always = {**hours, "weekly": {day: [ALL_DAY] for day in map(str, range(7))}, "closed_dates": []}
    call("PATCH", f"/v1/partner/restaurants/{shop}/settings", owner, {"opening_hours": always})


def restore_hours() -> None:
    for shop, (owner, hours) in STATE.get("hours", {}).items():
        call("PATCH", f"/v1/partner/restaurants/{shop}/settings", owner, {"opening_hours": hours})
        print(f"  restored the real opening hours of {shop}")


def park_extra_riders() -> None:
    """Riders 2-4 only exist for this check: take them offline again so job offers reach the rider app
    (rider@yummychops.test) when someone tests on a phone."""
    for rider in ("rider2", "rider3", "rider4"):
        try:
            call("PUT", "/v1/rider/availability", rider, {"online": False})
        except Fail as exc:
            print(f"  could not take {rider} offline: {exc}")


def check(name: str, condition: Any, detail: Any = "") -> None:
    passed = bool(condition)
    RESULTS.append((CURRENT[0], name, passed, "" if passed else str(detail)[:600]))
    print(
        f"  {'PASS' if passed else 'FAIL'} {name}" + ("" if passed else f"  ::  {str(detail)[:600]}"),
        flush=True,
    )
    if not passed:
        raise Fail(name)


def flow(fn: Callable[[], None]) -> Callable[[], None]:
    FLOWS.append(fn)
    return fn


def wrong(code: str) -> str:
    return "".join("1" if ch != "1" else "2" for ch in str(code)) or "0000"


def items_of(resp: Any) -> list[dict]:
    if isinstance(resp, list):
        return resp
    for key in ("items", "results", "data", "orders", "restaurants"):
        if isinstance(resp, dict) and isinstance(resp.get(key), list):
            return resp[key]
    raise Fail(f"expected a list, got keys {list(resp) if isinstance(resp, dict) else type(resp)}")


def complete_sandbox(resp: dict) -> None:
    """Approve a local-sandbox checkout (card/bank payment) if the response is one."""
    nested = resp.get("checkout") or resp.get("payment") or {}
    ref = resp.get("reference") or nested.get("reference")
    url = resp.get("authorization_url") or nested.get("authorization_url") or ""
    if ref and "sandbox-checkout" in url:
        call("POST", f"/v1/dev/sandbox-checkout/{ref}/complete?outcome=success", expect=303)


def quote(who: str = "customer", *, restaurant_id: str = JJ, lines: list | None = None, **extra: Any) -> dict:
    body: dict[str, Any] = {
        "restaurant_id": restaurant_id,
        "lines": lines or JJ_LINES,
        "fulfillment": "delivery",
    }
    body |= extra
    if body["fulfillment"] == "delivery":
        body.setdefault("delivery_address", ADDRESS)
    return call("POST", "/v1/quotes", who, body, expect=201)


def place(who: str = "customer", *, number: str | None = None, **kw: Any) -> tuple[dict, dict]:
    """`number`: the phone number of the checkout's first field."""
    q = quote(who, **kw)
    body = {"quote_id": q["id"], "channel": "web"} | ({"contact_phone": number} if number else {})
    return call("POST", "/v1/orders", who, body, expect=201, idem=True), q


def pay_by_card(order_id: str, who: str = "customer") -> dict:
    co = call("POST", f"/v1/orders/{order_id}/checkout", who, {}, idem=True)
    complete_sandbox(co)
    return co


def get_order(order_id: str, who: str = "customer") -> dict:
    return call("GET", f"/v1/orders/{order_id}", who)


def paid_order(who: str = "customer", **kw: Any) -> dict:
    order, _ = place(who, **kw)
    pay_by_card(order["id"], who)
    return get_order(order["id"], who)


def find_offer(order_id: str, seconds: int = 20) -> tuple[str, dict]:
    deadline = time.time() + seconds
    while time.time() < deadline:
        for rider in RIDERS:
            for offer in items_of(call("GET", "/v1/rider/offers", rider)):
                oid = offer.get("order_id") or (offer.get("order") or {}).get("id")
                if oid == order_id:
                    return rider, offer
        time.sleep(1)
    raise Fail(f"no rider was offered order {order_id} within {seconds}s")


def ledger_balanced() -> None:
    data = call("GET", "/v1/admin/ledger", "finance")
    tb = data["trial_balance"]
    check("ledger balances (debits = credits)", tb["debits_kobo"] == tb["credits_kobo"], tb)


ACCEPTED = ("restaurant_accepted", "preparing", "rider_assigned", "ready_for_pickup")


def shop_step(base: str, step: str, staff: str, body: dict | None = None) -> dict:
    """A shop action on an order. In phone-test mode (`dev.mjs api --lan`) the demo shop autopilot may have done
    it already (409): then the order as the shop sees it now is returned instead."""
    r = call("POST", f"{base}/{step}", staff, body, expect=(200, 409))
    if "error" not in r:
        return r
    parts = base.split("/")
    orders = items_of(call("GET", f"/v1/partner/restaurants/{parts[4]}/orders", staff))
    current = next((o for o in orders if o["id"] == parts[-1]), None)
    if current is None:
        raise Fail(f"{step} was refused and the shop no longer lists the order: {r}")
    print(f"    (the demo shop autopilot had already done '{step}')", flush=True)
    return current


def deliver(
    order_id: str,
    *,
    who: str = "customer",
    shop: str = JJ,
    staff: str = "kitchen",
    owner: str = "owner",
    has_shop: bool = True,
    probe_wrong_code: bool = False,
) -> tuple[dict, str]:
    """Shop accepts, the offered rider accepts, shop marks ready, rider picks up, travels and delivers with the
    customer's code (optionally trying a wrong code first; riders get 5 quick attempts, then 1 per 50 s)."""
    base = f"/v1/partner/restaurants/{shop}/orders/{order_id}"
    if has_shop:
        # Step 2 of the flow: the shop receives the order, accepts it and prepares it.
        inbox = items_of(call("GET", f"/v1/partner/restaurants/{shop}/orders", staff))
        check("shop receives the order", any(o["id"] == order_id for o in inbox), len(inbox))
        r = shop_step(base, "accept", staff, {"prep_minutes": 10})
        check("shop accepts the order", r["status"] in ACCEPTED, r["status"])
    # Step 3: a rider accepts the delivery, collects it and delivers it.
    rider, offer = find_offer(order_id)
    earned_before = call("GET", "/v1/rider/earnings", rider)
    r = call("POST", f"/v1/rider/offers/{offer['id']}/accept", rider)
    check(f"{RIDERS[rider]} accepts the delivery offer", r["status"] == "rider_assigned", r["status"])
    if has_shop:
        r = shop_step(base, "ready", owner)
        check("shop marks the order ready", r.get("ready_at"), r)
    r = call("POST", f"/v1/rider/deliveries/{order_id}/pickup", rider)
    check("rider picks it up", r.get("status") == "picked_up", r.get("status"))
    call("POST", "/v1/rider/location", rider, {"lat": 6.443, "lng": 3.465})
    tracking = call("GET", f"/v1/orders/{order_id}/tracking", who)
    check("customer can track the rider", tracking, tracking)
    r = call("POST", f"/v1/rider/deliveries/{order_id}/in-transit", rider)
    check("rider is on the way", r.get("status") not in (None, "picked_up"), r.get("status"))
    call("GET", f"/v1/orders/{order_id}/codes", rider, expect=(403, 404))
    check("rider cannot read the customer's codes", True)
    codes = call("GET", f"/v1/orders/{order_id}/codes", who)
    code = codes.get("delivery_code")
    check("customer has a delivery code", code, codes)
    if probe_wrong_code:
        call(
            "POST",
            f"/v1/rider/deliveries/{order_id}/deliver",
            rider,
            {"code": wrong(code)},
            expect=(400, 403, 409, 422),
        )
        check("a wrong delivery code is refused", True)
    call("POST", f"/v1/rider/deliveries/{order_id}/deliver", rider, {"code": code})
    final = get_order(order_id, who)
    check(
        "delivered with the right code",
        final["status"] in ("delivered", "completed"),
        final["status"],
    )
    # Step 4: the customer has the order: it is completed and the rider's delivery earnings are recorded.
    for _ in range(20):
        if final["status"] == "completed":
            break
        time.sleep(0.5)
        final = get_order(order_id, who)
    check("order completed", final["status"] == "completed", final["status"])
    earned_after = call("GET", "/v1/rider/earnings", rider)
    earned = earned_after["balance_kobo"] - earned_before["balance_kobo"]
    check(
        f"rider's delivery earnings recorded ({naira(earned)})",
        earned > 0
        and earned == offer.get("payout_kobo", earned)
        and earned_after["deliveries_completed"] == earned_before["deliveries_completed"] + 1,
        {"earned": earned, "offer": offer.get("payout_kobo"), "after": earned_after["deliveries_completed"]},
    )
    return final, rider


OWNED_SHOPS: dict[str, str] = {}


def ensure_accounts(beauty_shop: str | None = None) -> None:
    """Seed the base demo users if the emulator was restarted, and add riders 2-4 (and a beauty-shop owner)."""
    os.environ["FIREBASE_AUTH_EMULATOR_HOST"] = EMULATOR
    import firebase_admin
    from firebase_admin import auth

    try:
        token("customer")
    except Fail:  # the emulator was restarted: seed the base demo users first
        sys.path.insert(0, str(Path(__file__).parent))
        import seed_auth_emulator

        seed_auth_emulator.main()
    if not firebase_admin._apps:
        firebase_admin.initialize_app(options={"projectId": PROJECT})
    wanted = [
        (uid, EMAILS[name], f"Demo Rider {uid[-1]}", ["rider"], {})
        for name, uid in RIDERS.items()
        if name != "rider1"
    ]
    if beauty_shop:
        OWNED_SHOPS[beauty_shop] = "owner"  # the demo shop owner keeps every shop a journey gave it
        wanted.append(
            (
                "demo-beauty-owner-1",
                EMAILS["beauty"],
                "Beauty Shop Owner",
                ["restaurant_owner"],
                dict(OWNED_SHOPS),
            )
        )
        TOKENS.pop("beauty", None)
    for uid, email, name, roles, shops in wanted:
        try:
            auth.update_user(uid, email=email, password=PASSWORD, display_name=name, email_verified=True)
        except auth.UserNotFoundError:
            auth.create_user(uid=uid, email=email, password=PASSWORD, display_name=name, email_verified=True)
        auth.set_custom_user_claims(uid, {"roles": roles, "restaurant_roles": shops})


# A tiny placeholder for the photo of an ID card (only a JPEG's header): the API checks the kind, not the picture.
ID_PHOTO = base64.b64encode(bytes([0xFF, 0xD8, 0xFF, 0xE0]) + bytes(64)).decode()


def send_id_card(who: str) -> dict:
    """What a new rider does in the rider app after signing up (docs/adr/0039-riders-one-id-card.md): says which ID
    card it is, takes a photo of it, then Submit. A placeholder stands in for the photo."""
    TOKENS.pop(who, None)  # a fresh sign-in token carries the rider role given at sign-up
    call("PUT", "/v1/rider/kyc", who, {"id_type": "national_id"})
    call("POST", "/v1/rider/kyc/documents/id_card", who, {"data": ID_PHOTO})
    return call("POST", "/v1/rider/kyc/submit", who)


def riders_online() -> None:
    for i, rider in enumerate(RIDERS):
        call("PUT", "/v1/rider/availability", rider, {"online": True})
        call(
            "POST",
            "/v1/rider/location",
            rider,
            {"lat": LEKKI["lat"] + 0.002 * i, "lng": LEKKI["lng"] + 0.002 * i},
        )


# The local API's own secret for its timers (scripts/dev.mjs); a server that is really online has another one.
INTERNAL_SECRET = os.environ.get("E2E_INTERNAL_SECRET", "local-dev-only")
CHAPMAN, DODO, MOIMOI = f"{JJ}-drink-0", "jj-dodo", "jj-moimoi"
ONE_DODO = [{"item_id": DODO, "quantity": 1}]


def sweep() -> dict:
    """What the server does by itself every five minutes: look for orders that wait for somebody."""
    r = client.post(f"{API}/internal/jobs/sweep", headers={"X-Internal-Token": INTERNAL_SECRET})
    if r.status_code != 200:
        raise Fail(f"the sweep answered {r.status_code}: {r.text[:300]}")
    return r.json()


@contextlib.contextmanager
def other_limits(**groups: dict[str, Any]) -> Iterator[None]:
    """Shorter waiting times for a while, set as the team sets them in the Command Centre, and then back."""
    path = "/v1/admin/config/operations"
    before = call("GET", path, "admin")
    before.pop("defaults", None)
    call("PUT", path, "admin", before | {g: {**before[g], **fields} for g, fields in groups.items()})
    try:
        yield
    finally:
        call("PUT", path, "admin", before | {"version": call("GET", path, "admin")["version"]})


@contextlib.contextmanager
def nobody_rides() -> Iterator[None]:
    """All riders are offline for a while."""
    for rider in RIDERS:
        call("PUT", "/v1/rider/availability", rider, {"online": False})
    try:
        yield
    finally:
        riders_online()


def until(what: Callable[[], Any], seconds: float = 20, every: float = 1) -> Any:
    """Asks again until there is an answer (or gives back the last one that was none)."""
    deadline = time.time() + seconds
    while not (found := what()) and time.time() < deadline:
        time.sleep(every)
    return found


def base_of(order_id: str) -> str:
    return f"/v1/partner/restaurants/{JJ}/orders/{order_id}"


def cooking(who: str = "customer", **kw: Any) -> dict:
    """An order that the kitchen has accepted (the customer's last choice for sold-out things is kept, so say it)."""
    o = paid_order(who, **{"if_unavailable": "ask"} | kw)
    shop_step(base_of(o["id"]), "accept", "kitchen", {"prep_minutes": 10})
    return o


def at_the_shop(order_id: str) -> dict:
    """The order as the shop sees it."""
    listed = items_of(call("GET", f"/v1/partner/restaurants/{JJ}/orders", "kitchen", params={"limit": 200}))
    return next(o for o in listed if o["id"] == order_id)


def refunds_of(order_id: str, who: str = "customer") -> list[dict]:
    return call("GET", f"/v1/orders/{order_id}/refunds", who)


def finance_agrees(order_id: str) -> dict:
    """The refund that waits for finance is approved."""
    waiting = items_of(call("GET", "/v1/admin/refunds", "finance"))
    row = next(r for r in waiting if r["order_id"] == order_id and r["status"] == "requested")
    return call(
        "POST",
        f"/v1/admin/refunds/{row['id']}/decision",
        "finance",
        {"approve": True, "note": "E2E check"},
    )


def finish(order_id: str, who: str = "customer") -> dict:
    """Ready, collected and delivered by whoever has it or takes it now."""
    shop_step(base_of(order_id), "ready", "kitchen")
    if get_order(order_id, who)["status"] == "rider_assigned":
        rider = next(
            r for r in RIDERS if any(d["id"] == order_id for d in call("GET", "/v1/rider/deliveries", r))
        )
    else:
        rider, offer = find_offer(order_id)
        call("POST", f"/v1/rider/offers/{offer['id']}/accept", rider)
    job = f"/v1/rider/deliveries/{order_id}"
    call("POST", f"{job}/pickup", rider, pickup_code(order_id))
    call("POST", f"{job}/in-transit", rider)
    code = call("GET", f"/v1/orders/{order_id}/codes", who)["delivery_code"]
    call("POST", f"{job}/deliver", rider, {"code": code})
    return until(lambda: (o := get_order(order_id, who))["status"] == "completed" and o, 10, 0.5)


def pickup_code(order_id: str) -> dict:
    """The shop's code for the rider, when the settings ask for one."""
    return {"code": code} if (code := at_the_shop(order_id).get("pickup_code")) else {}


# ---------------------------------------------------------------------------------------------- journeys
@flow
def public_browsing() -> None:
    """Browsing without signing in: cities, services, shops, menus, search, Discover"""
    check("API healthy", call("GET", "/v1/health"))
    call("GET", "/v1/ready")
    check("API ready (database and stores reachable)", True)
    cities = str(call("GET", "/v1/cities")).lower()
    check("Lagos and Enugu are live cities", "lagos" in cities and "enugu" in cities, cities[:200])
    services = {s["id"]: s for s in call("GET", "/v1/services")}
    check(
        "Order Food, Pharmacy, Beauty & Skin Care, Shop & Groceries, Buy Foodstuff and Package Delivery are available",
        all(services.get(v, {}).get("available") for v in (*SHOP_SERVICES, "parcel")),
        services.keys(),
    )
    for city, vertical in ((c, v) for c in ("lagos", "enugu") for v in SHOP_SERVICES):
        shops = items_of(call("GET", "/v1/restaurants", params={"city": city, "vertical": vertical}))
        check(f"{vertical} shops listed in {city.title()}", len(shops) > 0, len(shops))
    detail = call("GET", f"/v1/restaurants/{JJ}")
    check("menu loads for Jollof Junction", "jj-party-jollof" in str(detail), list(detail))
    found = items_of(call("GET", "/v1/search", params={"q": "jollof", "city": "lagos"}))
    check("search finds jollof", len(found) > 0, found)
    feed = call("GET", "/v1/discover/dishes", params={"city": "lagos"})
    check("Discover feed has dish sections", len(feed.get("sections", [])) >= 1, list(feed))
    public = call("GET", "/v1/config/public")
    check("the fees are given in words, with the current rates", "service fee" in public["fees_text"], public)


@flow
def customer_account() -> None:
    """Customer account: profile, saved addresses, favourites, notifications and the phones they go to"""
    me = call("GET", "/v1/me", "customer")
    check("signed-in customer profile", me.get("uid") or me.get("id"), me)
    addr = call("POST", "/v1/me/addresses", "customer", ADDRESS | {"label": "E2E Office"}, expect=(200, 201))
    aid = addr.get("id") or (addr.get("address") or {}).get("id")
    check("address saved", aid, addr)
    listed = items_of(call("GET", "/v1/me/addresses", "customer"))
    check("address listed", any(a.get("id") == aid for a in listed), listed)
    call("DELETE", f"/v1/me/addresses/{aid}", "customer", expect=(200, 204))
    check("address deleted", True)
    call("PUT", f"/v1/me/favourites/{JJ}", "customer", {"favourite": True}, expect=(200, 204, 422))
    call("GET", "/v1/me/notifications", "customer")
    check("notifications load", True)
    phones = len(call("GET", "/v1/me/export", "customer")["phones"])
    phone = {"installation_id": f"e2e-{uuid.uuid4().hex}"}
    where = {"app": "customer", "platform": "android"}
    call("POST", "/v1/me/devices", "customer", phone | where, expect=204)
    check("a phone gets notifications", len(call("GET", "/v1/me/export", "customer")["phones"]) == phones + 1)
    call("POST", "/v1/me/devices/forget", "customer", phone, expect=204)
    check("signing out ends that", len(call("GET", "/v1/me/export", "customer")["phones"]) == phones)
    call("POST", "/v1/me/devices/problem", "customer", where | {"reason": "end-to-end check"}, expect=204)
    call("GET", "/v1/me/deletion-check", "customer", expect=(204, 409))
    refused = call("GET", "/v1/me/deletion-check", "rider1", expect=409)
    check("a rider's account is closed by customer care", "customercare@" in str(refused), refused)


@flow
def allergy_warning() -> None:
    """Allergies saved in the profile: a dish in the cart that lists one is pointed out, and can still be ordered"""
    detail = call("GET", f"/v1/restaurants/{JJ}")
    items = [i for sec in detail["sections"] for i in sec["items"] if i.get("is_available", True)]
    risky = next(i for i in items if i.get("allergens"))
    saved = call("GET", "/v1/me/profile", "customer").get("allergens") or []
    lines = [line_for(detail, risky["id"], 3)]
    try:
        call("PATCH", "/v1/me/profile", "customer", {"allergens": risky["allergens"][:1]})
        q = quote(lines=lines)
        check(
            "the quote names the dish and the allergy",
            q["allergy_warnings"] == [{"item": risky["name"], "allergies": risky["allergens"][:1]}],
            (risky["name"], risky["allergens"], q["allergy_warnings"]),
        )
        call("PATCH", "/v1/me/profile", "customer", {"allergens": []})
        check("without allergies there is no warning", quote(lines=lines)["allergy_warnings"] == [])
    finally:
        call("PATCH", "/v1/me/profile", "customer", {"allergens": saved})


@flow
def food_delivery_card() -> None:
    """Food: order Jollof Junction, pay by card (sandbox), kitchen, rider, delivery code, review"""
    riders_online()
    q = quote()
    b = q["breakdown"]
    parts = (
        b["subtotal_kobo"]
        + b["delivery_fee_kobo"]
        + b["service_fee_kobo"]
        + b["small_order_fee_kobo"]
        + b["vat_kobo"]
    )
    check("quote totals add up", b["total_kobo"] == parts - b["discount_kobo"], b)
    order = call(
        "POST", "/v1/orders", "customer", {"quote_id": q["id"], "channel": "web"}, expect=201, idem=True
    )
    check("order created as a draft", order["status"] == "draft", order["status"])
    for old in ("wallet", "cash"):  # an app from before ADR-0038 still offers them
        r = call(
            "POST",
            f"/v1/orders/{order['id']}/checkout",
            "customer",
            {"provider": old},
            idem=True,
            expect=422,
        )
        check(f"paying by {old} is refused in plain words", "update the app" in r["error"]["message"], r)
    co = pay_by_card(order["id"])
    check("checkout charges the quoted total", co["amount_kobo"] == b["total_kobo"], co)
    o = get_order(order["id"])
    check(
        "payment verified, order sent to the kitchen",
        o["status"] == "submitted_to_restaurant" and o["payment"]["status"] == "paid",
        (o["status"], o.get("payment")),
    )
    listed = items_of(call("GET", f"/v1/partner/restaurants/{JJ}/orders", "owner"))
    check("kitchen sees the order", any(x["id"] == order["id"] for x in listed))
    deliver(order["id"], probe_wrong_code=True)
    call(
        "POST",
        f"/v1/orders/{order['id']}/review",
        "customer",
        {"food_rating": 5, "delivery_rating": 5, "comment": "E2E check: hot and on time"},
    )
    check("customer reviews the order", True)
    events = items_of(call("GET", f"/v1/orders/{order['id']}/events", "customer"))
    check("order timeline records each step", len(events) >= 6, len(events))
    earnings = call("GET", "/v1/rider/earnings", "rider1")
    check("rider earnings load", earnings is not None)
    ledger_balanced()
    STATE["completed_order"] = order["id"]


@flow
def scheduled_order() -> None:
    """Food for later: paid now, waits for its time; one that must start now goes at once"""
    noon_tomorrow = time.strftime("%Y-%m-%dT11:00:00Z", time.gmtime(time.time() + 86400))
    order, q = place(scheduled_for=noon_tomorrow)
    pay_by_card(order["id"])
    o = get_order(order["id"])
    check(
        "paid, it waits until the shop has to start on it",
        o["status"] == "paid" and o["progress"]["label"] == "Scheduled",
        (o["status"], o["progress"]),
    )
    accept = f"/v1/partner/restaurants/{JJ}/orders/{order['id']}/accept"
    r = call("POST", accept, "owner", {"prep_minutes": 15}, expect=409)
    check("the shop can't start on it early", r["error"]["code"] == "invalid_transition", r)
    call("POST", f"/v1/orders/{order['id']}/cancel", "customer", {"reason": "E2E check: plans changed"})
    o = get_order(order["id"])
    check(
        "until then the customer can cancel it and gets everything back",
        o["status"] == "refunded" and o["refund_total_kobo"] == q["breakdown"]["total_kobo"],
        (o["status"], o.get("refund_total_kobo")),
    )
    # As soon as an order for later may be (30 minutes) is less than the shop and the rider need: it can't wait.
    soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 31 * 60))
    order, q = place(scheduled_for=soon)
    pay_by_card(order["id"])
    o = get_order(order["id"])
    check(
        "an order that has to be started now goes to the shop straight away",
        o["status"] in ("submitted_to_restaurant", "restaurant_accepted", "preparing"),
        (o["status"], q.get("estimated_delivery_at")),
    )
    # The team stops it: finance approves the refund, and the customer sees where it stands.
    call(
        "POST",
        f"/v1/admin/orders/{order['id']}/transition",
        "admin",
        {"to": "refund_pending", "reason": "E2E check: the shop has run out"},
    )
    refund = next(
        r for r in items_of(call("GET", "/v1/admin/refunds", "finance")) if r["order_id"] == order["id"]
    )
    check("the refund waits for finance", refund["status"] == "requested", refund)
    call(
        "POST",
        f"/v1/admin/refunds/{refund['id']}/decision",
        "finance",
        {"approve": True, "note": "E2E check"},
    )
    o = get_order(order["id"])
    check(
        "finance approves it and the customer has everything back",
        o["status"] == "refunded" and o["refund_total_kobo"] == q["breakdown"]["total_kobo"],
        (o["status"], o.get("refund_total_kobo")),
    )
    ledger_balanced()


def naira(kobo: int) -> str:
    return f"NGN {kobo / 100:,.2f}"


@flow
def food_one_payment_covers_everything() -> None:
    """Food in one checkout: the customer pays food + delivery fee + service fee (+VAT) once; a rider is then found"""
    riders_online()
    who = "friend"  # not a Yummy Chops Plus member, so the full delivery and service fees are charged
    check("this customer pays full fees (no Plus membership)", not call("GET", "/v1/plus", who).get("member"))
    q = quote(who)
    b = q["breakdown"]
    print(
        f"    quote: food {naira(b['subtotal_kobo'])} + delivery {naira(b['delivery_fee_kobo'])}"
        f" + service {naira(b['service_fee_kobo'])} + VAT {naira(b['vat_kobo'])}"
        f" - discount {naira(b['discount_kobo'])} = {naira(b['total_kobo'])}",
        flush=True,
    )
    check(
        "the quote charges food, a delivery fee and a service fee",
        b["subtotal_kobo"] > 0 and b["delivery_fee_kobo"] > 0 and b["service_fee_kobo"] > 0,
        b,
    )
    fees = b["delivery_fee_kobo"] + b["service_fee_kobo"] + b["small_order_fee_kobo"] + b["vat_kobo"]
    check(
        "total = food + delivery fee + service fee + VAT",
        b["total_kobo"] == b["subtotal_kobo"] + fees - b["discount_kobo"],
        b,
    )

    order = call("POST", "/v1/orders", who, {"quote_id": q["id"], "channel": "app"}, expect=201, idem=True)
    co = call("POST", f"/v1/orders/{order['id']}/checkout", who, {}, idem=True)
    check(
        f"one checkout asks for the whole {naira(b['total_kobo'])}", co["amount_kobo"] == b["total_kobo"], co
    )
    complete_sandbox(co)
    # The receipt of what was just paid for (ADR-0019): shown once paid, kept once printed.
    shown = call("GET", f"/v1/orders/{order['id']}/receipt", who)
    check(
        "the receipt repeats the payment: same total, charges add up",
        shown["total_kobo"] == b["total_kobo"]
        and sum(c["amount_kobo"] for c in shown["charges"]) == b["total_kobo"]
        and not shown["saved"],
        shown,
    )
    printed = call("POST", f"/v1/orders/{order['id']}/receipt", who)
    mine = items_of(call("GET", "/v1/receipts", who))
    check(
        "PRINT keeps the receipt under My receipts",
        printed["saved"] and printed["print_count"] == 1 and any(m["order_id"] == order["id"] for m in mine),
        [m["number"] for m in mine],
    )
    payments = items_of(call("GET", f"/v1/orders/{order['id']}/payments", who))
    check(
        "exactly one payment, for the full total",
        len(payments) == 1
        and payments[0]["amount_kobo"] == b["total_kobo"]
        and payments[0]["status"] == "succeeded",
        payments,
    )
    o = get_order(order["id"], who)
    check("paid once, the order goes to the kitchen", o["status"] == "submitted_to_restaurant", o["status"])

    # The kitchen accepts, then dispatch looks for a rider: the delivery fee in that same payment pays the rider.
    _, rider = deliver(order["id"], who=who)
    check(f"a rider was found and delivered it ({RIDERS[rider]})", True)
    full = call("GET", f"/v1/admin/orders/{order['id']}", "admin")
    s = full["order"]["settlement"]
    kitchen = b["subtotal_kobo"] - s["commission_kobo"] - s["restaurant_funded_discount_kobo"]
    platform = b["total_kobo"] - s["restaurant_earning_kobo"] - s["rider_pay_kobo"]
    print(
        f"    split of the one payment: kitchen {naira(s['restaurant_earning_kobo'])}"
        f" (food minus {s['commission_bps'] / 100:g}% commission), rider {naira(s['rider_pay_kobo'])},"
        f" Yummy Chops {naira(platform)} (commission + fees, including {naira(b['vat_kobo'])} VAT held for the tax office)",
        flush=True,
    )
    check("the kitchen gets the food minus commission", s["restaurant_earning_kobo"] == kitchen, s)
    check("the rider is paid from the delivery fee", 0 < s["rider_pay_kobo"] <= b["delivery_fee_kobo"], s)
    check(
        "kitchen + rider + Yummy Chops = exactly what the customer paid",
        platform == s["commission_kobo"] + fees - s["platform_funded_discount_kobo"] - s["rider_pay_kobo"],
        (platform, s, b),
    )
    ledger_balanced()


@flow
def food_pickup() -> None:
    """Food pickup: the customer collects at the counter with a pickup code"""
    o = paid_order(fulfillment="pickup")
    base = f"/v1/partner/restaurants/{JJ}/orders/{o['id']}"
    shop_step(base, "accept", "kitchen", {"prep_minutes": 10})
    r = shop_step(base, "ready", "owner")
    check("order ready for pickup", r["status"] == "ready_for_pickup", r["status"])
    codes = call("GET", f"/v1/orders/{o['id']}/codes", "customer")
    call(
        "POST",
        f"{base}/handover",
        "owner",
        {"code": wrong(codes["pickup_code"])},
        expect=(400, 403, 409, 422),
    )
    check("a wrong pickup code is refused", True)
    call("POST", f"{base}/handover", "owner", {"code": codes["pickup_code"]})
    final = get_order(o["id"])
    check("handed over and completed", final["status"] in ("completed", "delivered"), final["status"])
    ledger_balanced()


@flow
def beauty_order() -> None:
    """Beauty & Skin Care: order from a Lagos shop, the shop owner accepts, a rider delivers"""
    riders_online()
    shops = items_of(call("GET", "/v1/restaurants", params={"city": "lagos", "vertical": "beauty"}))
    shop = next((s for s in shops if s.get("is_open", True) and s.get("is_accepting_orders", True)), shops[0])
    detail = call("GET", f"/v1/restaurants/{shop['id']}")
    line = first_orderable_line(detail)
    ensure_accounts(beauty_shop=shop["id"])
    open_all_day(shop["id"], "beauty")
    o = paid_order(restaurant_id=shop["id"], lines=[line])
    check(
        f"beauty order at {shop.get('name')} paid and sent to the shop",
        o["status"] == "submitted_to_restaurant",
        o["status"],
    )
    deliver(o["id"], shop=shop["id"], staff="beauty", owner="beauty")
    ledger_balanced()


def first_orderable_line(detail: dict) -> dict:
    items: list[dict] = []
    menu = detail.get("menu") if isinstance(detail.get("menu"), dict) else detail
    for cat in (menu.get("sections") or []) + (menu.get("categories") or []):
        items += cat.get("items", [])
    items += menu.get("items", []) or []
    groups = {g["id"]: g for g in (menu.get("option_groups") or detail.get("option_groups") or [])}
    for item in items:
        if item.get("is_available") is False:
            continue
        selections = []
        for gid in item.get("option_group_ids", []):
            group = groups.get(gid, {})
            need = group.get("min_select") or group.get("min") or (1 if group.get("required") else 0)
            if need:
                choices = [c["id"] for c in group.get("choices", []) if c.get("is_available", True)][:need]
                selections.append({"group_id": gid, "choice_ids": choices})
        return {"item_id": item["id"], "quantity": 1} | ({"selections": selections} if selections else {})
    raise Fail(f"no orderable item in {detail.get('id')} (keys {list(detail)})")


SHOP_SERVICES = ("food", "grocery", "pharmacy", "market", "beauty")


def line_for(detail: dict, item_id: str, quantity: int = 1) -> dict:
    """A cart line for one product, picking the first choice wherever one is required (weight, pack size)."""
    item = next(i for sec in detail["sections"] for i in sec["items"] if i["id"] == item_id)
    selections = []
    for gid in item.get("option_group_ids", []):
        group = detail["option_groups"][gid]
        if group["min_select"]:
            picks = [c["id"] for c in group["choices"] if c.get("is_available", True)][: group["min_select"]]
            selections.append({"group_id": gid, "choice_ids": picks})
    return {"item_id": item_id, "quantity": quantity} | ({"selections": selections} if selections else {})


def shop_order(shop_id: str, basket: list[tuple[str, int]], sent: str, what: str) -> dict:
    """Order from a shop that sells by the aisle: browse it, pay in one payment, the shop packs, a rider
    delivers. Returns the shop page."""
    riders_online()
    detail = call("GET", f"/v1/restaurants/{shop_id}")
    name = detail["restaurant"]["name"]
    products = [i for sec in detail["sections"] for i in sec["items"]]
    check(f"{name}: products are listed by the aisle", len(detail["sections"]) >= 3, len(detail["sections"]))
    check(
        f"{name}: every product shows its size or measure",
        all(i.get("unit_label") or i.get("kind") == "combo" for i in products),
        [i["name"] for i in products if not i.get("unit_label") and i.get("kind") != "combo"][:5],
    )
    ensure_accounts(beauty_shop=shop_id)  # the demo shop-owner account now owns this shop
    open_all_day(shop_id, "beauty")
    lines = [line_for(detail, item_id, qty) for item_id, qty in basket]
    q = quote(restaurant_id=shop_id, lines=lines)
    b = q["breakdown"]
    order = call(
        "POST", "/v1/orders", "customer", {"quote_id": q["id"], "channel": "app"}, expect=201, idem=True
    )
    co = call("POST", f"/v1/orders/{order['id']}/checkout", "customer", {}, idem=True)
    check(
        f"{what}: one payment of {naira(b['total_kobo'])} covers the products, delivery and service fee",
        co["amount_kobo"] == b["total_kobo"]
        and b["total_kobo"]
        == b["subtotal_kobo"]
        + b["delivery_fee_kobo"]
        + b["service_fee_kobo"]
        + b["small_order_fee_kobo"]
        + b["vat_kobo"]
        - b["discount_kobo"],
        b,
    )
    complete_sandbox(co)
    o = get_order(order["id"])
    check(f"{what} order paid and sent to the shop", o["status"] == "submitted_to_restaurant", o["status"])
    check(f'the customer reads "{sent}"', o["progress"]["label"] == sent, o["progress"])
    deliver(o["id"], shop=shop_id, staff="beauty", owner="beauty")
    ledger_balanced()
    return detail


@flow
def grocery_order() -> None:
    """Groceries: a supermarket basket (water, rice, eggs by the crate) paid once, packed and delivered"""
    shops = items_of(call("GET", "/v1/restaurants", params={"city": "lagos", "vertical": "grocery"}))
    check("supermarkets and convenience stores are listed", len(shops) >= 2, [s["name"] for s in shops])
    detail = shop_order(
        "g-freshbasket",
        [("fb-water-75x12", 2), ("fb-rice-5kg", 1), ("fb-eggs", 1)],
        "Sent to the store",
        "groceries",
    )
    stock = [i["is_available"] for sec in detail["sections"] for i in sec["items"]]
    check(
        "the store shows what is out of stock as well as what is in",
        True in stock and False in stock,
        stock[:8],
    )


@flow
def pharmacy_order() -> None:
    """Pharmacy: over-the-counter products delivered; prescription-only medicines cannot be ordered"""
    detail = shop_order(
        "p-carefirst",
        [("cf-paracetamol-12", 2), ("cf-multivitamin-30", 1)],
        "Sent to the pharmacy",
        "pharmacy",
    )
    listed = {i["id"] for sec in detail["sections"] for i in sec["items"]}
    check(
        "the pharmacy page hides prescription-only medicines",
        "cf-amoxicillin-500" not in listed,
        sorted(listed)[:6],
    )
    found = call("GET", "/v1/search", params={"q": "amoxicillin", "city": "lagos"})
    check("search does not offer them either", "amoxicillin" not in str(found).lower(), str(found)[:200])
    refused = call(
        "POST",
        "/v1/quotes",
        "customer",
        {
            "restaurant_id": "p-carefirst",
            "lines": [{"item_id": "cf-amoxicillin-500", "quantity": 1}],
            "fulfillment": "delivery",
            "delivery_address": ADDRESS,
        },
        expect=409,
    )
    check(
        "ordering one by its id is refused: it needs a prescription",
        refused["error"]["details"].get("reason") == "prescription_required",
        refused,
    )


@flow
def mixed_cart_one_payment() -> None:
    """Mixed cart (ADR-0030): a meal, a pharmacy item and a beauty item in one cart; the beauty item is removed;
    one payment pays an order per shop, and ONE rider collects them all by the planned route (ADR-0031)"""
    riders_online()
    beauty = items_of(call("GET", "/v1/restaurants", params={"city": "lagos", "vertical": "beauty"}))[0]["id"]
    pharmacy = "p-carefirst"
    ensure_accounts(beauty_shop=pharmacy)
    ensure_accounts(beauty_shop=beauty)  # the demo shop-owner account works both shops
    for shop in (pharmacy, beauty):
        open_all_day(shop, "beauty")
    cart = {
        JJ: JJ_LINES,
        pharmacy: [line_for(call("GET", f"/v1/restaurants/{pharmacy}"), "cf-vitamin-c-20", 2)],
        beauty: [first_orderable_line(call("GET", f"/v1/restaurants/{beauty}"))],
    }
    quotes = {shop: quote(restaurant_id=shop, lines=lines) for shop, lines in cart.items()}
    # A second run on the same stack finds the customer with Yummy Chops Plus (`plus_and_rewards`): delivery is free.
    plus = call("GET", "/v1/plus", "customer").get("member")
    check(
        "one quote per shop in the cart, each with its own delivery fee"
        + (" (free with Plus)" if plus else ""),
        plus or all(q["breakdown"]["delivery_fee_kobo"] > 0 for q in quotes.values()),
        {s: q["breakdown"]["delivery_fee_kobo"] for s, q in quotes.items()},
    )
    del quotes[beauty]  # the customer removes the beauty item in the cart and reviews the total again
    orders = {
        shop: call(
            "POST", "/v1/orders", "customer", {"quote_id": q["id"], "channel": "app"}, expect=201, idem=True
        )
        for shop, q in quotes.items()
    }
    total = sum(q["breakdown"]["total_kobo"] for q in quotes.values())
    co = call(
        "POST", "/v1/checkouts", "customer", {"order_ids": [o["id"] for o in orders.values()]}, idem=True
    )
    check(
        f"ONE checkout of {naira(total)} for the {len(orders)} shops' orders",
        co["amount_kobo"] == total and co["authorization_url"] and len(co["orders"]) == len(orders),
        co,
    )
    complete_sandbox(co)
    call("POST", "/v1/payments/verify", "customer", {"reference": co["reference"]})
    for shop, order in orders.items():
        o = get_order(order["id"])
        check(
            f"{shop}: paid by the one payment and sent to the shop",
            o["status"] == "submitted_to_restaurant",
            o,
        )
        payments = items_of(call("GET", f"/v1/orders/{order['id']}/payments", "customer"))
        check(
            f"{shop}: its own share of the payment ({naira(quotes[shop]['breakdown']['total_kobo'])})",
            [(p["amount_kobo"], p["status"]) for p in payments]
            == [(quotes[shop]["breakdown"]["total_kobo"], "succeeded")],
            payments,
        )
    mine = {o["id"] for o in items_of(call("GET", "/v1/orders", "customer"))}
    check("the customer sees each order in Orders", all(o["id"] in mine for o in orders.values()))
    deliver_trip(orders, {JJ: ("kitchen", "owner"), pharmacy: ("beauty", "beauty")})
    ledger_balanced()


def deliver_trip(
    orders: dict[str, dict],
    staff: dict[str, tuple[str, str]],
    who: str = "customer",
    phone: str | None = None,
) -> None:
    """ADR-0031: one rider collects every shop's order of a mixed cart, by the planned route, then delivers them
    all with the customer's one code."""
    for shop, order in orders.items():
        base = f"/v1/partner/restaurants/{shop}/orders/{order['id']}"
        r = shop_step(base, "accept", staff[shop][0], {"prep_minutes": 10})
        check(f"{shop} accepts its order", r["status"] in ACCEPTED, r["status"])
    ids = [o["id"] for o in orders.values()]
    deadline, found = time.time() + 20, None
    while found is None and time.time() < deadline:
        for rider in RIDERS:
            for offer in items_of(call("GET", "/v1/rider/offers", rider)):
                if offer.get("order_id") in ids:
                    found = (rider, offer)
        if found is None:
            time.sleep(1)
    if found is None:
        raise Fail("no rider was offered the trip")
    rider, offer = found
    check(
        f"ONE offer for the whole trip: {len(offer.get('pickups', []))} pickups for {RIDERS[rider]}",
        sorted(offer.get("trip_order_ids", [])) == sorted(ids) and len(offer.get("pickups", [])) == len(ids),
        offer,
    )
    call("POST", f"/v1/rider/offers/{offer['id']}/accept", rider)
    for oid in ids:
        check(f"order {oid[:6]} is on {RIDERS[rider]}'s trip", get_order(oid, who).get("rider_name"), oid)
    trip = call("GET", "/v1/rider/trip", rider)["trips"][0]
    stops = trip["stops"]
    print(
        "    planned route: "
        + " -> ".join(s["name"] or "customer" for s in stops)
        + f" ({trip['total_km']} km, ~{trip['total_minutes']} min, {trip['route_source']})",
        flush=True,
    )
    check(
        "the trip lists every shop to collect from (with its phone), then the customer",
        [s["kind"] for s in stops] == ["pickup"] * len(ids) + ["dropoff"]
        and all(s["phone"] for s in stops[:-1]),
        stops,
    )
    check(
        "the rider gets a Google Maps link for the whole route",
        "google.com/maps/dir" in trip["navigation_url"],
    )
    if phone:
        check(f"the rider sees the customer's phone ({phone})", stops[-1].get("phone") == phone, stops[-1])
    for stop in stops[:-1]:
        shop = next(k for k, o in orders.items() if o["id"] == stop["order_id"])
        shop_step(f"/v1/partner/restaurants/{shop}/orders/{stop['order_id']}", "ready", staff[shop][1])
        r = call("POST", f"/v1/rider/deliveries/{stop['order_id']}/pickup", rider)
        check(f"collected at {stop['name']}", r.get("status") == "picked_up", r.get("status"))
    codes = {call("GET", f"/v1/orders/{oid}/codes", who)["delivery_code"] for oid in ids}
    check("one delivery code for the whole trip", len(codes) == 1, len(codes))
    for oid in ids:
        call("POST", f"/v1/rider/deliveries/{oid}/in-transit", rider)
        call("POST", f"/v1/rider/deliveries/{oid}/deliver", rider, {"code": next(iter(codes))})
    for oid in ids:
        final = get_order(oid, who)
        for _ in range(20):
            if final["status"] == "completed":
                break
            time.sleep(0.5)
            final = get_order(oid, who)
        check(f"order {oid[:6]} delivered and completed", final["status"] == "completed", final["status"])
    check("the trip is finished", call("GET", "/v1/rider/trip", rider)["trips"] == [])


@flow
def guest_mixed_cart_far_away() -> None:
    """The owner's phone test (2026-11-26): a guest (no sign-in) in Ikeja, ~19 km from the Lekki shops, buys from
    three shops, must give a phone number, pays once, sees the orders in Orders; the rider sees the customer's phone"""
    riders_online()
    r = httpx.post(
        f"http://{EMULATOR}/identitytoolkit.googleapis.com/v1/accounts:signUp?key=demo-key",
        json={"returnSecureToken": True},
        timeout=20,
    )
    TOKENS["guest"] = r.json()["idToken"]
    check("a guest gets in without signing in", call("GET", "/v1/me", "guest") is not None)
    beauty = items_of(call("GET", "/v1/restaurants", params={"city": "lagos", "vertical": "beauty"}))[0]["id"]
    pharmacy = "p-carefirst"
    ensure_accounts(beauty_shop=pharmacy)
    ensure_accounts(beauty_shop=beauty)
    for shop in (pharmacy, beauty):
        open_all_day(shop, "beauty")
    ikeja = {"line1": "12 Allen Avenue", "area": "Ikeja", "location": {"lat": 6.6018, "lng": 3.3515}}
    cart = {
        JJ: JJ_LINES,
        pharmacy: [line_for(call("GET", f"/v1/restaurants/{pharmacy}"), "cf-vitamin-c-20", 1)],
        beauty: [first_orderable_line(call("GET", f"/v1/restaurants/{beauty}"))],
    }
    quotes = {}
    for shop, lines in cart.items():
        body = {"restaurant_id": shop, "lines": lines, "fulfillment": "delivery", "delivery_address": ikeja}
        quotes[shop] = call("POST", "/v1/quotes", "guest", body, expect=(201, 409))
    check(
        "every shop delivers to Ikeja (anywhere in Lagos), ~19 km away",
        all("error" not in q for q in quotes.values()),
        {s: q.get("error") for s, q in quotes.items()},
    )
    first = next(iter(quotes.values()))
    refused = call(
        "POST",
        "/v1/orders",
        "guest",
        {"quote_id": first["id"], "channel": "app"},
        expect=(400, 422),
        idem=True,
    )
    check(
        "no phone number: the order is refused with a clear message", "phone" in str(refused).lower(), refused
    )
    phone = "+2348031234567"
    orders = {
        shop: call(
            "POST",
            "/v1/orders",
            "guest",
            {"quote_id": q["id"], "channel": "app", "contact_phone": phone},
            expect=201,
            idem=True,
        )
        for shop, q in quotes.items()
    }
    t0 = time.time()
    co = call("POST", "/v1/checkouts", "guest", {"order_ids": [o["id"] for o in orders.values()]}, idem=True)
    complete_sandbox(co)
    paid = call("POST", "/v1/payments/verify", "guest", {"reference": co["reference"]})
    check(
        f"one payment for 3 shops, confirmed in {time.time() - t0:.1f} s",
        paid.get("status") == "succeeded" and time.time() - t0 < 10,
        paid,
    )
    listed = {o["id"]: o["status"] for o in items_of(call("GET", "/v1/orders", "guest"))}
    check(
        "the guest's Orders lists all three orders, in progress",
        all(listed.get(o["id"]) not in (None, "draft", "pending_payment") for o in orders.values()),
        listed,
    )
    deliver_trip(
        orders,
        {JJ: ("kitchen", "owner"), pharmacy: ("beauty", "beauty"), beauty: ("beauty", "beauty")},
        who="guest",
        phone=phone,
    )
    ledger_balanced()


@flow
def market_order() -> None:
    """Buy Foodstuff: a shopper buys foodstuff by market measures (beef by weight, a soup combo, yam)"""
    shops = items_of(call("GET", "/v1/restaurants", params={"city": "lagos", "vertical": "market"}))
    check("market shoppers are listed and say so", all(s.get("badge") == "Shopper" for s in shops), shops[:2])
    detail = shop_order(
        "m-lekki-market",
        [("lm-beef", 1), ("lm-combo-egusi", 1), ("lm-yam-tuber", 2)],
        "Sent to your shopper",
        "foodstuff",
    )
    measures = {i.get("unit_label") for sec in detail["sections"] for i in sec["items"]}
    check(
        "foodstuff is sold by market measures",
        {"derica", "half paint"} <= measures,
        sorted(m for m in measures if m)[:10],
    )


@flow
def parcel_bike_delivery() -> None:
    """Package Delivery (book a bike rider): Lekki to Victoria Island with pickup and drop-off codes"""
    riders_online()
    q = call(
        "POST",
        "/v1/parcels/quotes",
        "customer",
        {
            "pickup": PICKUP,
            "dropoff": DROPOFF_VI,
            "size": "small",
            "category": "documents",
            "description": "E2E contract",
        },
        expect=201,
    )
    check("parcel quote has a price", q.get("breakdown", {}).get("total_kobo", 0) > 0, q.get("breakdown"))
    order = call("POST", "/v1/parcels", "customer", {"quote_id": q["id"]}, expect=201, idem=True)
    check("parcel booked", order.get("vertical") == "parcel", order.get("vertical"))
    pay_by_card(order["id"])
    o = get_order(order["id"])
    check("parcel paid", o["payment"]["status"] == "paid", (o["status"], o.get("payment")))
    deliver(order["id"], has_shop=False)
    ledger_balanced()


@flow
def interstate_waybill() -> None:
    """Interstate waybill: Lagos to Enugu, hub drop-off, line-haul trip, collection with a code"""
    check("waybill origins listed", call("GET", "/v1/waybill/origins"))
    q = call(
        "POST",
        "/v1/waybills/quotes",
        "customer",
        {
            "origin_city": "lagos",
            "destination_city": "enugu",
            "first_mile": "dropoff",
            "last_mile": "collect",
            "sender": WAYBILL_SENDER,
            "recipient": WAYBILL_RECIPIENT,
            "size": "small",
            "weight_kg": 3.2,
            "category": "clothing",
            "description": "E2E: two ankara dresses",
        },
        expect=201,
    )
    order = call(
        "POST", "/v1/waybills", "customer", {"quote_id": q["id"], "channel": "web"}, expect=201, idem=True
    )
    pay_by_card(order["id"])
    o = get_order(order["id"])
    wb = o.get("waybill") or {}
    code = wb.get("tracking_code") or o.get("tracking_code")
    origin = wb.get("origin_hub_id") or (wb.get("origin_hub") or {}).get("id")
    dest = wb.get("destination_hub_id") or (wb.get("destination_hub") or {}).get("id")
    check(
        "waybill paid, tracking code issued",
        o["payment"]["status"] == "paid" and code and origin and dest,
        (o["status"], wb),
    )
    check("the tracking number starts with YCW", code.startswith("YCW"), code)
    hub_post("/v1/admin/waybills/receive", {"hub_id": origin, "tracking_code": code})
    check("origin hub receives the parcel", True)
    hub_post(
        "/v1/admin/waybills/depart",
        {"hub_id": origin, "tracking_codes": [code], "trip_reference": "E2E-TRIP-1"},
    )
    check("line-haul trip departs", True)
    hub_post("/v1/admin/waybills/arrive", {"hub_id": dest, "tracking_code": code})
    check("destination hub receives it", True)
    tracked = call("GET", f"/v1/track/{code}")
    check(
        "public tracking says ready for collection",
        "collection" in str(tracked.get("label", "")).lower(),
        tracked,
    )
    codes = call("GET", f"/v1/orders/{order['id']}/codes", "customer")
    collect = codes.get("pickup_code")  # the recipient shows the pickup code at the hub
    check("customer has a pickup code for the hub", collect, list(codes))
    hub_post(
        "/v1/admin/waybills/collect",
        {"hub_id": dest, "tracking_code": code, "code": wrong(collect)},
        expect=422,
    )
    check("a wrong pickup code is refused at the hub", True)
    hub_post("/v1/admin/waybills/collect", {"hub_id": dest, "tracking_code": code, "code": collect})
    tracked = call("GET", f"/v1/track/{code}")
    check(
        "public tracking shows it collected",
        "collect" in str(tracked).lower() or "delivered" in str(tracked).lower(),
        tracked,
    )
    ledger_balanced()


def hub_post(path: str, body: dict, expect: int | tuple[int, ...] = (200, 201, 204)) -> Any:
    try:
        return call("POST", path, "hub", body, expect=expect)
    except Fail as exc:
        if " 403:" not in str(exc):
            raise
        return call("POST", path, "admin", body, expect=expect)  # the demo hub agent may be scoped to one hub


@flow
def group_order_split_bill() -> None:
    """Group order: a friend joins with a code, each adds food, the bill is split and each pays a share"""
    riders_online()
    start = {
        "restaurant_id": JJ,
        "fulfillment": "delivery",
        "delivery_address": ADDRESS,
        "split_mode": "each",
    }
    nobody_to_call = start | {"delivery_address": {k: v for k, v in ADDRESS.items() if k != "contact_phone"}}
    if not call("GET", "/v1/me", "customer").get("phone"):
        call("POST", "/v1/group-orders", "customer", nobody_to_call, expect=422)
        check("a delivered group order needs a number the rider can call", True)
    g = call("POST", "/v1/group-orders", "customer", start, expect=201)
    gid = g["id"]
    code = g.get("code") or g.get("join_code") or g.get("invite_code")
    check("group created with a join code", code, list(g))
    call("POST", "/v1/group-orders/join", "friend", {"code": code})
    check("friend joins", True)
    call("PUT", f"/v1/group-orders/{gid}/lines", "customer", {"lines": [JJ_LINES[0] | {"quantity": 1}]})
    call("PUT", f"/v1/group-orders/{gid}/lines", "friend", {"lines": [JJ_LINES[1]]})
    for who in ("customer", "friend"):
        call("PUT", f"/v1/group-orders/{gid}/ready", who, {"ready": True})
    call("POST", f"/v1/group-orders/{gid}/lock", "customer", {})
    call("POST", f"/v1/group-orders/{gid}/checkout", "customer", {"channel": "web"}, idem=True)
    check("host locks the basket and checks out", True)
    for who in ("customer", "friend"):
        complete_sandbox(call("POST", f"/v1/group-orders/{gid}/pay", who, {}, idem=True))
    g2 = call("GET", f"/v1/group-orders/{gid}", "customer")
    order_id = g2.get("order_id") or (g2.get("order") or {}).get("id")
    check(
        "everyone paid their share; one order created",
        order_id,
        {k: g2.get(k) for k in ("status", "order_id")},
    )
    o = get_order(order_id)
    check(
        "group order sent to the kitchen",
        o["status"] == "submitted_to_restaurant",
        (o["status"], o.get("payment")),
    )
    deliver(order_id)
    ledger_balanced()


@flow
def plus_and_rewards() -> None:
    """Yummy Chops Plus and rewards: subscribe, member benefit on a quote, referral code, points"""
    plus = call("GET", "/v1/plus", "customer")
    if not plus.get("member"):
        # A practice stack that was started again still has the payments and none of the documents. Whoever paid today is a
        # member again with this request, and is not asked for the money a second time.
        asked = call("POST", "/v1/plus/subscribe", "customer", {}, expect=(200, 201, 422), idem=True)
        if "error" not in asked:
            complete_sandbox(asked)
        plus = call("GET", "/v1/plus", "customer")
    check("customer is a Plus member", plus.get("member") and plus.get("membership"), plus.get("membership"))
    b = quote()["breakdown"]
    check("member benefit shows on the quote", b["discount_kobo"] > 0 or b["delivery_fee_kobo"] == 0, b)
    rewards = call("GET", "/v1/rewards", "customer")
    check("points balance and referral code", "points" in rewards, list(rewards))
    ref = rewards.get("referral_code") or (rewards.get("referral") or {}).get("code")
    if ref:
        r = client.post(
            f"{API}/v1/rewards/referral",
            json={"code": ref},
            headers={"Authorization": f"Bearer {token('friend')}"},
        )
        check(
            "friend can apply the referral code (or already has)",
            r.status_code in (200, 201, 409, 422),
            r.text[:300],
        )
    if rewards.get("points", 0) >= 500:
        call("POST", "/v1/rewards/redeem", "customer", {"points": 500}, idem=True)
        check("500 points redeemed for a voucher", True)


@flow
def support_and_disputes() -> None:
    """Support: a ticket on a delivered order reaches the support desk; a dispute can be raised"""
    oid = STATE.get("completed_order")
    check("a delivered order is available", oid)
    t = call(
        "POST",
        "/v1/support/tickets",
        "customer",
        {
            "order_id": oid,
            "category": "quality",
            "description": "E2E check: the food was cold",
            "channel": "web",
        },
    )
    tid = t.get("id") or (t.get("ticket") or {}).get("id")
    desk = items_of(call("GET", "/v1/admin/support/tickets", "support"))
    check("support agent sees the ticket", any(x.get("id") == tid for x in desk), tid)
    answer = "E2E check: sorry about that, we have told the kitchen"
    call(
        "PATCH",
        f"/v1/admin/support/tickets/{tid}",
        "support",
        {"status": "resolved", "resolution": answer},
    )
    mine = next(x for x in items_of(call("GET", "/v1/support/tickets", "customer")) if x["id"] == tid)
    check(
        "the customer reads the answer", mine["status"] == "resolved" and mine["resolution"] == answer, mine
    )
    check("and nothing the team keeps to itself", not {"assigned_to", "priority"} & set(mine), list(mine))
    still_open = items_of(call("GET", "/v1/admin/support/tickets", "support", params={"status": "active"}))
    check("an answered ticket leaves the desk's list", all(x["id"] != tid for x in still_open), tid)
    r = client.post(
        f"{API}/v1/orders/{oid}/dispute",
        json={"reason": "E2E check: a drink was missing"},
        headers={"Authorization": f"Bearer {token('customer')}"},
    )
    check("dispute accepted or explained", r.status_code in (200, 201, 409, 422), r.text[:300])
    report = {
        "reason": "wrong",
        "answer": "E2E check: an answer from Yummy",
        "question": "E2E check",
        "channel": "app",
    }
    flagged = call("POST", "/v1/support/answer-reports", "customer", report, expect=201)
    asked = call("POST", "/v1/me/closure-request", "rider4", expect=201)
    desk = items_of(call("GET", "/v1/admin/support/tickets", "support", params={"status": "active"}))
    seen = next((x for x in desk if x["id"] == flagged["id"]), {})
    check(
        "an answer of Yummy's that a customer reports is on the desk's list with its text",
        seen.get("category") == "ai_answer" and report["answer"] in seen.get("description", ""),
        seen,
    )
    call(
        "PATCH",
        f"/v1/admin/support/tickets/{flagged['id']}",
        "support",
        {"status": "resolved", "resolution": "E2E check: thank you"},
    )
    check(
        "a rider who wants their account closed is on the desk's list", asked["id"] in {x["id"] for x in desk}
    )
    call(
        "PATCH",
        f"/v1/admin/support/tickets/{asked['id']}",
        "support",
        {"status": "resolved", "resolution": "E2E check: closed as you asked"},
    )


@flow
def rider_emergency() -> None:
    """A rider in trouble: the alert reaches the Command Centre at once, with where they are, until it is closed"""
    alert = call("POST", "/v1/rider/emergency", "rider2", {"description": "E2E check: not a real emergency"})
    call("PUT", f"/v1/rider/emergency/{alert['id']}/location", "rider2", LEKKI)
    shown = next((a for a in call("GET", "/v1/admin/emergencies", "support") if a["id"] == alert["id"]), None)
    check(
        "the team sees who, where and how to call them",
        shown and shown["location"]["lat"] == LEKKI["lat"] and shown["rider"]["uid"] == RIDERS["rider2"],
        shown,
    )
    call("GET", "/v1/admin/emergencies", "customer", expect=403)
    call(
        "PATCH",
        f"/v1/admin/support/tickets/{alert['id']}",
        "support",
        {"status": "resolved", "resolution": "E2E check"},
    )
    left = [a["id"] for a in call("GET", "/v1/admin/emergencies", "support")]
    check("dealt with, it leaves every page", alert["id"] not in left, left)


@flow
def partner_tools() -> None:
    """Partner dashboard tools: menu item add/hide/delete, pause orders, analytics, settlements, balance"""
    menu = call("GET", f"/v1/partner/restaurants/{JJ}/menu", "owner")
    cat = (menu.get("categories") or [{}])[0].get("id")
    item = call(
        "POST",
        f"/v1/partner/restaurants/{JJ}/items",
        "owner",
        {
            "category_id": cat,
            "name": "E2E Test Plate",
            "price_kobo": 150_000,
            "description": "From the E2E check",
        },
    )
    iid = item.get("id") or (item.get("item") or {}).get("id")
    check("owner adds a menu item", iid, item)
    call("PATCH", f"/v1/partner/restaurants/{JJ}/items/{iid}/availability", "kitchen", {"available": False})
    check("kitchen hides it (sold out)", True)
    call("DELETE", f"/v1/partner/restaurants/{JJ}/items/{iid}", "owner", expect=(200, 204))
    check("owner deletes it", True)
    call("PUT", f"/v1/partner/restaurants/{JJ}/accepting", "owner", {"accepting": False})
    shut = call("GET", f"/v1/restaurants/{JJ}")["restaurant"]
    call("PUT", f"/v1/partner/restaurants/{JJ}/accepting", "owner", {"accepting": True})
    check(
        "pausing orders shows on the public page",
        shut.get("is_accepting_orders") is False,
        shut.get("is_accepting_orders"),
    )
    reopened = call("GET", f"/v1/restaurants/{JJ}")["restaurant"]
    check(
        "resuming orders shows too",
        reopened.get("is_accepting_orders") is True,
        reopened.get("is_accepting_orders"),
    )
    for path in ("analytics", "settlements"):
        call("GET", f"/v1/partner/restaurants/{JJ}/{path}", "owner")
    check("analytics and settlements load", True)


@flow
def a_login_for_the_shop() -> None:
    """Somebody at a shop gets a login of their own: found by address, staff see orders but no money, and it ends"""
    shop, everybody = f"/v1/partner/restaurants/{JJ}", f"/v1/admin/restaurants/{JJ}/people"
    who = call("POST", "/v1/admin/team/find", "admin", {"email": EMAILS["friend"]})
    check("an administrator finds them by their address", who["email"] == EMAILS["friend"], who)
    page = f"{everybody}/{who['uid']}"
    call("GET", f"{shop}/orders", "friend", expect=403)
    for other in ("support", "owner"):
        call("PUT", page, other, {"role": "staff"}, expect=403)
    call("PUT", page, "admin", {"role": "staff"})
    try:
        listed = {p["uid"]: p["role"] for p in call("GET", everybody, "admin")}
        check("they are on the shop's list", listed.get(who["uid"]) == "staff", listed)
        TOKENS.pop("friend", None)  # a fresh sign-in token carries the new role
        call("GET", f"{shop}/orders", "friend")
        for path in ("settlements", "analytics"):
            call("GET", f"{shop}/{path}", "friend", expect=403)
        call("PATCH", f"{shop}/settings", "friend", {}, expect=403)
        check("staff see the orders, but neither the money nor the settings", True)
    finally:
        call("PUT", page, "admin", {"role": None})
        TOKENS.pop("friend", None)
    call("GET", f"{shop}/orders", "friend", expect=403)
    check("taken away: they are a customer as before", call("GET", "/v1/me", "friend"))


@flow
def business_and_split_payments() -> None:
    """Businesses (ADR-0028): a business ID, a branch on the same menu, a bank account, a split card payment"""
    mine = call("GET", "/v1/partner/business", "owner")
    if any(r["restaurant_id"] == JJ for r in mine["without_business"]):
        call("POST", "/v1/partner/business", "owner", {"restaurant_id": JJ}, expect=201)
        mine = call("GET", "/v1/partner/business", "owner")
    business = next(b for b in mine["businesses"] if any(br["restaurant_id"] == JJ for br in b["branches"]))
    bid = business["id"]
    check("the shop has a business ID", re.fullmatch(r"YCB-[2-9A-HJ-NP-Z]{6}", bid), bid)
    if len(business["branches"]) == 1:
        business = call(
            "POST",
            f"/v1/partner/business/{bid}/branches",
            "owner",
            {
                "branch_name": "E2E Ikeja",
                "address": "1 Allen Avenue",
                "area": "Ikeja",
                "location": {"lat": 6.6018, "lng": 3.3515},
                "manager_phone": "+2348044444444",
            },
            expect=201,
        )
    branch = next(b for b in business["branches"] if not b["main"])
    TOKENS.pop("owner", None)  # a fresh sign-in lists the new branch
    menu = call("GET", f"/v1/partner/restaurants/{branch['restaurant_id']}/menu", "owner")
    main_menu = call("GET", f"/v1/partner/restaurants/{JJ}/menu", "owner")
    check(
        "the branch sells the main branch's menu",
        {i["id"] for i in menu["items"]} == {i["id"] for i in main_menu["items"]},
    )
    banks = call("GET", "/v1/partner/banks", "owner")
    connected = call(
        "PUT",
        f"/v1/partner/business/{bid}/bank",
        "owner",
        {"bank_code": banks[0]["code"], "account_number": "0123456789"},
    )
    check(
        "the bank account is connected; only its last 4 digits are kept",
        connected["bank_connected"]
        and connected["settlement_account_last4"] == "6789"
        and "0123456789" not in str(connected),
        connected,
    )
    riders_online()
    accounts = {
        a["account"]: a["balance_kobo"] for a in call("GET", "/v1/admin/ledger", "finance")["accounts"]
    }
    order = paid_order()
    board = items_of(call("GET", f"/v1/partner/restaurants/{JJ}/orders", "owner"))
    seen = next(o for o in board if o["id"] == order["id"])
    share, split = seen.get("restaurant_earning_kobo") or 0, seen["payment"].get("split_to_business_kobo")
    # A shop that owes money back (this check ran here before, and an order was called off) is not paid ahead.
    owes = accounts.get(f"liability:restaurant:{JJ}", 0) < 0
    check(
        "the card payment is split: the shop's share goes to its bank account",
        share > 0 and (split == share or (owes and not split)),
        seen["payment"],
    )
    deliver(order["id"])
    ledger_balanced()


@flow
def onboarding_applications() -> None:
    """Sign-ups: a brand-new person signs up, applies to ride and to list a shop; admin approves both"""
    email = f"applicant-{uuid.uuid4().hex[:8]}@yummychops.test"
    r = httpx.post(
        f"http://{EMULATOR}/identitytoolkit.googleapis.com/v1/accounts:signUp?key=demo-key",
        json={"email": email, "password": PASSWORD, "returnSecureToken": True},
        timeout=20,
    )
    check("a new customer signs up", r.status_code == 200, r.text[:200])
    EMAILS["applicant"], TOKENS["applicant"] = email, r.json()["idToken"]
    call("GET", "/v1/me", "applicant")
    rider_app = call(
        "POST",
        "/v1/applications/rider",
        "applicant",
        {
            "full_name": "E2E Applicant",
            "phone": "+2348099999999",
            "email": email,
            "residential_address": "1 Admiralty Way, Lekki",
            "vehicle": "motorcycle",
            "city": "lagos",
        },
    )
    sent = send_id_card("applicant")
    check("the new rider sends one ID card", sent["status"] == "submitted" and not sent["missing"], sent)
    shop_app = call(
        "POST",
        "/v1/applications/restaurant",
        "applicant",
        {
            "business_name": "E2E Test Kitchen",
            "cac_number": "RC1234567",
            "contact_name": "E2E Applicant",
            "contact_phone": "+2348099999999",
            "email": email,
            "address": "1 Admiralty Way",
            "area": "Lekki Phase 1",
            "location": LEKKI,
            # A second branch (ADR-0028); the bank account comes later, in the partner dashboard.
            "branches": [
                {
                    "address": "7 Ajose Adeogun Street",
                    "area": "Victoria Island",
                    "location": ADDRESS["location"],
                },
            ],
            "cuisines": ["nigerian"],
        },
    )
    check("rider and shop applications submitted", rider_app and shop_app)
    for app in (rider_app, shop_app):
        aid = app.get("id") or (app.get("application") or {}).get("id")
        call(
            "POST",
            f"/v1/admin/applications/{aid}/decision",
            "admin",
            {"approve": True, "reason": "E2E check"},
        )
    mine = items_of(call("GET", "/v1/applications/mine", "applicant"))
    check(
        "admin approves both",
        mine and all(a.get("status") == "approved" for a in mine),
        [a.get("status") for a in mine],
    )
    TOKENS.pop("applicant")  # a fresh token carries the new roles
    me = call("GET", "/v1/me", "applicant")
    check("the new rider and shop roles are on the account", "rider" in str(me), me)
    [business] = call("GET", "/v1/partner/business", "applicant")["businesses"]
    check(
        "the new business gets its ID and both branches",
        re.fullmatch(r"YCB-[2-9A-HJ-NP-Z]{6}", business["id"]) and len(business["branches"]) == 2,
        business,
    )
    listed = items_of(call("GET", "/v1/restaurants", params={"city": "lagos", "q": "E2E Test Kitchen"}))
    check("the new shop stays hidden until it is set up", not listed, [s.get("name") for s in listed])


@flow
def payouts_and_settlements() -> None:
    """Money out: rider cash-out, settlements generated"""
    earnings = call("GET", "/v1/rider/earnings", "rider1")
    available = next((v for k, v in earnings.items() if "available" in k and isinstance(v, int)), None)
    check("rider sees an available balance", available is not None, earnings)
    if available and available >= 100_000:
        if not earnings["bank"]:
            call("POST", "/v1/rider/payouts", "rider1", {"amount_kobo": 100_000}, idem=True, expect=422)
            check("a withdrawal needs a bank account first", True)
        [bank, *_] = call("GET", "/v1/rider/banks", "rider1")
        saved = call(
            "PUT", "/v1/rider/bank", "rider1", {"bank_code": bank["code"], "account_number": "0000000000"}
        )
        check(
            "the rider's bank account is kept, and shown to them by its last digits only",
            saved["account_last4"] == "0000" and "account_number" not in saved,
            saved,
        )
        p = call("POST", "/v1/rider/payouts", "rider1", {"amount_kobo": 100_000}, idem=True)
        pid = p.get("id") or (p.get("payout") or {}).get("id")
        row = next(r for r in items_of(call("GET", "/v1/admin/payouts", "finance")) if r["id"] == pid)
        check(
            "finance sees where to pay it",
            row["bank_name"] == bank["name"] and row["account_number"] == "0000000000" and row["rider_name"],
            row,
        )
        call(
            "POST",
            f"/v1/admin/payouts/{pid}/decision",
            "finance",
            {"approve": True, "bank_reference": "E2E-BANK-1"},
        )
        check("finance pays the rider's cash-out", True)
    [week_ago, now, tonight] = [
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + s)) for s in (-7 * 86400, 0, 3600)
    ]
    call(
        "POST",
        "/v1/admin/settlements/generate",
        "finance",
        {"period_start": week_ago, "period_end": tonight},
        expect=422,
    )
    check("no statement for a period that is not over", True)
    call("POST", "/v1/admin/settlements/generate", "finance", {"period_start": week_ago, "period_end": now})
    rows = items_of(call("GET", "/v1/admin/settlements", "finance"))
    check("weekly settlements generated", len(rows) > 0, rows[:1])
    ledger_balanced()


# ------------------------------------------------------------------------------- when something goes wrong
# Every situation in which somebody would wait without an answer (docs/UPGRADE_CHECKLIST.md names the tests of each).
@flow
def shop_refuses() -> None:
    """The shop can't take an order: the customer reads why and gets everything back; what ran out is off the menu"""
    o = paid_order()
    call(
        "POST",
        f"{base_of(o['id'])}/reject",
        "kitchen",
        {"reason": "The Chapman is finished", "sold_out_item_ids": [CHAPMAN]},
    )
    try:
        o = get_order(o["id"])
        off = o["cancellation"] or {}
        check(
            "the customer reads who called it off, and why",
            off["by"] == "shop" and "Chapman" in off["text"],
            off,
        )
        [refund] = refunds_of(o["id"])
        check(
            "everything goes back without anybody having to ask",
            refund["status"] == "paid_back" and refund["amount_kobo"] == o["breakdown"]["total_kobo"],
            refund,
        )
        menu = call("GET", f"/v1/restaurants/{JJ}")
        item = next(i for s in menu["sections"] for i in s["items"] if i["id"] == CHAPMAN)
        check("nobody else can order what ran out", item["is_available"] is False, item)
    finally:
        path = f"/v1/partner/restaurants/{JJ}/items/{CHAPMAN}/availability"
        call("PATCH", path, "kitchen", {"available": True})
    ledger_balanced()


@flow
def nobody_answers() -> None:
    """Nobody answers: a shop, a customer with a question, and no rider. Each order gets an answer all the same"""
    quick = {
        "shops": {"accept_seconds": 60},
        "riders": {"no_rider_minutes": 1},
        "changes": {"answer_minutes": 2},
    }
    with nobody_rides(), other_limits(**quick):
        silent = paid_order(lines=ONE_DODO)
        asked = cooking()
        change = {"line": 1, "item_id": CHAPMAN, "quantity": 2, "sold_out": False}
        question = call("POST", f"{base_of(asked['id'])}/changes", "kitchen", change)["changes"][0]
        alone = cooking(lines=ONE_DODO)
        print("    (waiting two minutes for the clocks of the server)", flush=True)

        def gone() -> dict | None:
            o = get_order(silent["id"])
            return o if o["status"] in ("refund_pending", "refunded") or o["accepted_at"] else None

        o = until(gone, 100, 3)
        check("an order that the shop leaves lying does not stay there", o, get_order(silent["id"]))
        if o["accepted_at"]:
            print("    (this stack's demo shops answer by themselves)", flush=True)
        else:
            check("the customer reads that the shop did not answer", o["cancellation"]["by"] == "system", o)
            check(
                "and has everything back",
                refunds_of(o["id"])[0]["status"] == "paid_back",
                refunds_of(o["id"]),
            )

        def alerted() -> bool:
            sweep()
            alerts = call("GET", "/v1/admin/alerts", "support")["items"]
            return any(a["order_id"] == alone["id"] and a["rule"] == "no_rider" for a in alerts)

        check("the team is alerted that no rider was found", until(alerted, 40, 5), alone["id"])
        o = get_order(alone["id"])
        check("the customer knows what the order waits for", (o["waiting"] or {}).get("text"), o["waiting"])

        def decided() -> dict | None:
            c = get_order(asked["id"])["changes"][0]
            return c if c["state"] != "waiting" else None

        c = until(decided, 90, 3)
        check(
            "a question without an answer is settled by taking the thing off",
            c and c["state"] == "removed" and c["answered_by"] == "nobody" and c["id"] == question["id"],
            c,
        )
        check(
            "and what it cost goes back",
            [r["amount_kobo"] for r in refunds_of(asked["id"])] == [c["refund_kobo"]],
            refunds_of(asked["id"]),
        )
    sweep()
    rider, offer = find_offer(alone["id"], 60)
    check("as soon as a rider is there, the order that waited is offered to them", offer, offer)
    call("POST", f"/v1/rider/offers/{offer['id']}/accept", rider)
    check("and arrives", finish(alone["id"]), get_order(alone["id"])["status"])
    left = [a for a in call("GET", "/v1/admin/alerts", "support")["items"] if a["order_id"] == alone["id"]]
    check("its alert has ended by itself", not [a for a in left if a["rule"] == "no_rider"], left)
    finish(asked["id"])
    ledger_balanced()


@flow
def rider_drops_out() -> None:
    """A rider gives a delivery back: another one gets it by itself, and a bad connection costs nobody anything"""
    riders_online()
    o = cooking(lines=ONE_DODO)
    first, offer = find_offer(o["id"])
    call("POST", f"/v1/rider/offers/{offer['id']}/accept", first)
    job = f"/v1/rider/deliveries/{o['id']}"
    call("POST", f"{job}/arrived", first, {"where": "shop"})
    call("POST", f"{job}/unassign", first, {"reason_code": "bike_problem"})
    second, offer = find_offer(o["id"], 40)
    check("the delivery is offered to somebody else at once", second != first, (first, second))
    call("POST", f"/v1/rider/offers/{offer['id']}/accept", second)
    texts = [e["text"] for e in call("GET", f"/v1/orders/{o['id']}/events", "customer")]
    check("the customer sees who comes now", sum("is your rider" in (t or "") for t in texts) == 2, texts)

    early = call("POST", f"{job}/pickup", second, {}, expect=409)
    check(
        "nothing is collected before the shop says it is ready", early["error"]["code"] == "not_ready", early
    )
    shop_step(base_of(o["id"]), "ready", "kitchen")
    # The rider taps "Collected" without a connection; the phone sends it when there is one again, twice to be sure.
    tapped = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 1))
    time.sleep(4)
    body = pickup_code(o["id"]) | {"at": tapped}
    once = call("POST", f"{job}/pickup", second, body)
    twice = call("POST", f"{job}/pickup", second, body)
    check(
        "a step sent late counts from when it was tapped, and only once",
        once["picked_up_at"][:19] == tapped[:19] and twice["status"] == once["status"] == "picked_up",
        (tapped, once["picked_up_at"], twice["status"]),
    )
    call("POST", f"{job}/in-transit", second)
    code = call("GET", f"/v1/orders/{o['id']}/codes", "customer")["delivery_code"]
    r = call("POST", f"{job}/deliver", first, {"code": code}, expect=(403, 404, 409))
    check("the rider who gave it back can't finish it", r["error"]["code"] == "not_your_delivery", r)
    call("POST", f"{job}/deliver", second, {"code": code})
    again = call("POST", f"{job}/deliver", second, {"code": code})
    check("delivered twice is delivered once", again["status"] in ("delivered", "completed"), again["status"])
    record = call("GET", "/v1/rider/record", first)
    check("the rider's record counts what they gave back", record["handed_back"] >= 1, record)
    ledger_balanced()


@flow
def sold_out_after_ordering() -> None:
    """Something is sold out after the order: the customer chooses, and gets back what they don't get"""
    riders_online()
    o = cooking()
    before = o["breakdown"]["total_kobo"]
    path = f"{base_of(o['id'])}/changes"
    change = {
        "id": f"e2e-{uuid.uuid4().hex[:12]}",
        "line": 1,
        "item_id": CHAPMAN,
        "quantity": 2,
        "sold_out": False,
    }
    rice = {"item_id": "jj-party-jollof", "selections": JJ_LINES[0]["selections"]}
    r = call("POST", path, "kitchen", change | {"replacement": rice}, expect=422)
    check("nobody pays more than they agreed to", r["error"]["details"]["difference_kobo"] > 0, r)
    call(
        "POST",
        path,
        "kitchen",
        change | {"replacement": {"item_id": MOIMOI}, "note": "The Chapman is finished"},
    )
    r = call("POST", f"{base_of(o['id'])}/ready", "kitchen", expect=409)
    check("the order is not ready while the customer chooses", "not chosen yet" in r["error"]["message"], r)
    c = get_order(o["id"])["changes"][0]
    check("the customer is asked, with what each answer gives back", len(c["choices"]) == 3, c)
    call("POST", f"/v1/orders/{o['id']}/changes/{c['id']}", "friend", {"answer": "accept"}, expect=(403, 404))
    after = call("POST", f"/v1/orders/{o['id']}/changes/{c['id']}", "customer", {"answer": "accept"})
    names = [line["name"] for line in after["lines"]]
    difference = before - after["breakdown"]["total_kobo"]
    check("they get the other thing instead", "Moi Moi" in names and "Chapman" not in names, names)
    check(
        "and the difference",
        difference > 0 and [x["amount_kobo"] for x in refunds_of(o["id"])] == [difference],
        (difference, refunds_of(o["id"])),
    )
    late = call(
        "POST", f"/v1/orders/{o['id']}/changes/{c['id']}", "customer", {"answer": "remove"}, expect=409
    )
    check("an answer counts once", late["error"]["code"] == "already_decided", late)
    check("the changed order arrives", finish(o["id"]), get_order(o["id"])["status"])

    o = cooking()
    call(
        "POST",
        f"{base_of(o['id'])}/changes",
        "kitchen",
        change | {"id": uuid.uuid4().hex, "replacement": {"item_id": MOIMOI}},
    )
    c = get_order(o["id"])["changes"][0]
    after = call("POST", f"/v1/orders/{o['id']}/changes/{c['id']}", "customer", {"answer": "remove"})
    check(
        "a replacement they don't want is left out and paid back",
        [line["name"] for line in after["lines"]] == ["Party Jollof Rice"]
        and refunds_of(o["id"])[0]["amount_kobo"] == before - after["breakdown"]["total_kobo"],
        (after["lines"], refunds_of(o["id"])),
    )
    finish(o["id"])

    o = cooking(if_unavailable="remove")
    r = call("POST", f"{base_of(o['id'])}/changes", "kitchen", change | {"id": uuid.uuid4().hex})
    check(
        "who said so before is not asked",
        r["changes"][0]["state"] == "removed" and r["changes"][0]["answered_by"] == "rule",
        r["changes"],
    )
    finish(o["id"])
    ledger_balanced()


@flow
def payments_that_go_wrong() -> None:
    """Money: the same order or payment sent twice counts once, and money for a cancelled order goes back"""
    q = quote()
    key = {"Authorization": f"Bearer {token('customer')}", "Idempotency-Key": uuid.uuid4().hex}
    body = {"quote_id": q["id"], "channel": "web"}
    sent = [client.post(f"{API}/v1/orders", json=body, headers=key).json()["id"] for _ in range(2)]
    check("an order sent twice over a bad connection is one order", sent[0] == sent[1], sent)
    co = call("POST", f"/v1/orders/{sent[0]}/checkout", "customer", {}, idem=True)
    for _ in range(3):
        complete_sandbox(co)  # the provider repeats its message
        call("POST", "/v1/payments/verify", "customer", {"reference": co["reference"]})
    paid = [
        p for p in call("GET", f"/v1/orders/{sent[0]}/payments", "customer") if p["status"] == "succeeded"
    ]
    o = get_order(sent[0])
    check("a payment reported again and again counts once", len(paid) == 1 and not refunds_of(o["id"]), paid)
    check(
        "and the order went to the shop once",
        o["status"] in ("submitted_to_restaurant", *ACCEPTED),
        o["status"],
    )
    call("POST", f"{base_of(o['id'])}/reject", "kitchen", {"reason": "E2E check: closing early"})

    late, _ = place(lines=ONE_DODO)
    co = call("POST", f"/v1/orders/{late['id']}/checkout", "customer", {}, idem=True)
    call("POST", f"/v1/orders/{late['id']}/cancel", "customer", {"reason": "E2E check: changed my mind"})
    complete_sandbox(co)  # the bank was slower than the customer
    rows = until(lambda: refunds_of(late["id"]), 10)
    check(
        "money that arrives for a cancelled order goes back by itself",
        rows and rows[0]["amount_kobo"] == co["amount_kobo"] and rows[0]["status"] == "paid_back",
        rows,
    )
    check(
        "and the order stays cancelled",
        get_order(late["id"])["status"] == "cancelled",
        get_order(late["id"])["status"],
    )

    # A bank transfer: the provider can't send the money back until it knows the account.
    o, _ = place(lines=ONE_DODO)
    co = call("POST", f"/v1/orders/{o['id']}/checkout", "customer", {}, idem=True)
    done = f"/v1/dev/sandbox-checkout/{co['reference']}/complete?outcome=success&channel=bank_transfer"
    call("POST", done, expect=303)
    call("POST", f"/v1/orders/{o['id']}/cancel", "customer", {}, expect=(200, 409))
    if get_order(o["id"])["status"] not in ("refund_pending", "refunded"):
        call("POST", f"{base_of(o['id'])}/reject", "kitchen", {"reason": "E2E check: closing early"})
    [row] = refunds_of(o["id"])
    check("a refund that is stuck says what is needed", row["status"] == "needs_details", row)
    url = f"/v1/orders/{o['id']}/refunds/{row['id']}/bank-details"
    bank = {"bank_code": call("GET", "/v1/banks", "customer")[0]["code"], "account_number": "0123456789"}
    look = call("POST", url, "customer", bank)
    check(
        "the customer sees whose account it is before it is sent",
        look["account_name"] and not look["sent"],
        look,
    )
    call("POST", url, "customer", bank | {"confirm": True})
    check(
        "then the money is on its way", refunds_of(o["id"])[0]["status"] == "paid_back", refunds_of(o["id"])
    )
    ledger_balanced()


@flow
def missing_and_wrong_food() -> None:
    """Something was missing, something was wrong: the thing itself is refunded, the shop hears it, nothing gets lost"""
    riders_online()
    o = cooking()
    check("an order arrives", finish(o["id"]), get_order(o["id"])["status"])
    asked = {
        "order_id": o["id"],
        "category": "missing_item",
        "description": "E2E check: only one Chapman came",
    }
    t = call(
        "POST", "/v1/support/tickets", "customer", asked | {"lines": [{"line": 1, "quantity": 1}]}, expect=201
    )
    check("the customer gets a number to ask by", t["reference"].startswith("HELP-") and t["answer_text"], t)
    call("POST", f"/v1/support/tickets/{t['id']}/photos", "customer", {"data": ID_PHOTO}, expect=201)
    call("GET", f"/v1/support/tickets/{t['id']}", "friend", expect=404)
    url = f"/v1/admin/support/tickets/{t['id']}"
    call("PATCH", url, "support", {"assigned_to": "me", "note": "E2E check: looks right"})
    told = call("GET", f"/v1/partner/restaurants/{JJ}/complaints", "kitchen")
    heard = next((x for x in told if x["id"] == t["id"]), None)
    check(
        "the shop reads the complaint, without the customer's name", heard and "Ada" not in str(heard), heard
    )
    call(
        "POST",
        f"/v1/partner/restaurants/{JJ}/complaints/{t['id']}/reply",
        "kitchen",
        {"text": "We packed two"},
    )
    path = f"/v1/admin/orders/{o['id']}/refund-proposal"
    plan = call("GET", path, "support", params={"reason_code": "missing_item", "lines": "1:1"})["plan"]
    share = {"reason_code": "missing_item", "lines": [{"line": 1, "quantity": 1}]}
    call(
        "PATCH",
        url,
        "support",
        {"status": "resolved", "resolution": "Sorry! The missing Chapman is refunded.", **share},
    )
    call("POST", "/v1/admin/refunds/none/decision", "support", {"approve": True}, expect=403)
    mine = call("GET", f"/v1/support/tickets/{t['id']}", "customer")
    check(
        "the customer sees that finance looks at it", mine["refund"]["status"] == "reviewing", mine["refund"]
    )
    finance_agrees(o["id"])
    [row] = refunds_of(o["id"])
    one = o["lines"][1]["line_total_kobo"] // 2
    check(
        "only what was missing goes back",
        row["status"] == "paid_back" and row["amount_kobo"] == plan["amount_kobo"] >= one,
        (row, plan),
    )

    wrong_one = {
        "order_id": o["id"],
        "category": "wrong_order",
        "description": "E2E check: beef and not chicken",
    }
    w = call(
        "POST",
        "/v1/support/tickets",
        "customer",
        wrong_one | {"lines": [{"line": 0, "quantity": 1}]},
        expect=201,
    )
    call(
        "PATCH",
        f"/v1/admin/support/tickets/{w['id']}",
        "support",
        {"status": "resolved", "resolution": "We told the kitchen"},
    )
    r = call(
        "POST", f"/v1/support/tickets/{w['id']}/reopen", "customer", {"text": "I would like my money back"}
    )
    check("not solved for the customer is not solved", r["status"] == "open", r["status"])
    share = {"reason_code": "wrong_item", "lines": [{"line": 0, "quantity": 1}]}
    call(
        "PATCH",
        f"/v1/admin/support/tickets/{w['id']}",
        "support",
        {"status": "resolved", "resolution": "You are right: we refund this plate", **share},
    )
    finance_agrees(o["id"])
    r = call("POST", f"/v1/support/tickets/{w['id']}/rating", "customer", {"stars": 4})
    check(
        "in the end it is refunded, and they say how we did",
        r["refund"]["status"] == "paid_back" and r["rating"] == 4,
        r,
    )
    check("both refunds are on the order", len(refunds_of(o["id"])) == 2, refunds_of(o["id"]))
    ledger_balanced()


@flow
def delivered_but_not_received() -> None:
    """'Delivered', but the customer has nothing: the money stays put until our team has looked, then it goes back"""
    riders_online()
    o = cooking(lines=ONE_DODO)
    finish(o["id"])
    o = call(
        "POST", f"/v1/orders/{o['id']}/dispute", "customer", {"reason": "E2E check: nobody came to my door"}
    )
    check("the order is stopped and looked into", o["status"] == "disputed", o["status"])
    desk = call("GET", "/v1/admin/support/tickets", "support", params={"status": "active"})
    mine = [t for t in items_of(desk) if t["order_id"] == o["id"]]
    check(
        "our team has it on its list with the customer's words",
        len(mine) == 1 and "my door" in str(mine),
        mine,
    )
    page = call("GET", f"/v1/admin/orders/{o['id']}", "admin")
    moves = {m["to"] for m in page["moves"]}
    check("the team can decide either way", {"completed", "refund_pending"} <= moves, moves)
    call(
        "POST",
        f"/v1/admin/orders/{o['id']}/transition",
        "admin",
        {"to": "refund_pending", "reason": "The photo shows another door", "reason_code": "not_delivered"},
    )
    finance_agrees(o["id"])
    o = get_order(o["id"])
    [row] = refunds_of(o["id"])
    check(
        "all of it goes back",
        o["status"] == "refunded" and row["amount_kobo"] == o["breakdown"]["total_kobo"],
        (o["status"], row),
    )
    ledger_balanced()


@flow
def the_team_steps_in() -> None:
    """An order that is stuck: the team chooses the rider, delivers only with a confirmation, and all of it is on record"""
    with nobody_rides():
        o = cooking(lines=ONE_DODO)
        page = f"/v1/admin/orders/{o['id']}"
        can = call("GET", page, "admin")["rider_actions"]
        check("the team can choose a rider for it", can == {"choose": True, "take_off": False}, can)
        given = {"rider_uid": RIDERS["rider2"], "reason": "E2E check: they are around the corner"}
        r = call("POST", f"{page}/assign-rider", "admin", given, expect=409)
        check("it is told what speaks against a rider", r["error"]["details"]["problems"], r)
        r = call("POST", f"{page}/assign-rider", "admin", given | {"override": True})
        check("and can decide all the same", r["rider_id"] == RIDERS["rider2"], r["rider_id"])
        call(
            "POST", f"{page}/unassign-rider", "admin", {"reason": "E2E check: they did not answer the phone"}
        )
        call(
            "POST", f"{page}/assign-rider", "admin", given | {"rider_uid": RIDERS["rider3"], "override": True}
        )
        shop_step(base_of(o["id"]), "ready", "kitchen")
        for to in ("picked_up", "in_transit"):
            call(
                "POST",
                f"{page}/transition",
                "admin",
                {"to": to, "reason": "E2E check: the rider's phone is dead"},
            )
        done = {"to": "delivered", "reason": "E2E check: the rider's phone is dead"}
        call("POST", f"{page}/transition", "admin", done, expect=422)
        said = {"kind": "called_customer", "note": "Ada says that she has it"}
        call("POST", f"{page}/transition", "admin", done | {"confirmation": said})
        o = until(lambda: (x := get_order(o["id"]))["status"] == "completed" and x, 10, 0.5)
        check("nothing is delivered without somebody confirming it", o, "not completed")
        history = [e["actor_type"] for e in call("GET", page, "admin")["events"]]
        check("the order says who did what", history.count("staff") >= 6, history)
        audit = {
            a["action"] for a in items_of(call("GET", "/v1/admin/audit", "admin", params={"limit": 100}))
        }
        needed = {"order.moved", "order.rider_assigned", "order.rider_removed"}
        check("and so does the audit log", needed <= audit, needed - audit)
    i = {"title": "E2E check: rain in Lekki", "description": "Riders are slower today", "priority": "high"}
    alert = call("POST", "/v1/admin/incidents", "support", i, expect=201)
    call(
        "POST", f"/v1/admin/alerts/{alert['id']}", "support", {"status": "resolved", "note": "It has stopped"}
    )
    left = [a["id"] for a in call("GET", "/v1/admin/alerts", "support")["items"]]
    check("an incident is opened and solved", alert["id"] not in left, left)
    ledger_balanced()


@flow
def choosing_food() -> None:
    """Choosing: filters, a misspelt search, favourites, ordering the same again, and a shop that takes a break"""
    here = {"lat": ADDRESS["location"]["lat"], "lng": ADDRESS["location"]["lng"], "city": "lagos"}
    near = call(
        "GET",
        "/v1/restaurants",
        params=here | {"max_km": 5, "min_rating": 4, "sort": "distance", "limit": 50},
    )
    rows = items_of(near)
    check(
        "only shops that fit the filters, the nearest first",
        rows
        and all(r["distance_km"] <= 5 and r["rating"] >= 4 for r in rows)
        and [r["distance_km"] for r in rows] == sorted(r["distance_km"] for r in rows),
        [(r["name"], r.get("distance_km"), r.get("rating")) for r in rows][:6],
    )
    found = call("GET", "/v1/search", params=here | {"q": "jolof"})
    check("a misspelt search still finds jollof", "Jollof" in str(found), str(found)[:300])

    call("PUT", f"/v1/me/favourites/{JJ}", "customer", {"favourite": True})
    mine = call("GET", "/v1/me/profile", "customer")["favourite_restaurant_ids"]
    listed = items_of(call("GET", "/v1/restaurants", params={"vertical": "all", "ids": ",".join(mine)}))
    check("a favourite is kept with the account", JJ in [r["id"] for r in listed], mine)
    call("PUT", f"/v1/me/favourites/{JJ}", "customer", {"favourite": False})

    o, _ = place(lines=ONE_DODO)
    again = call("POST", f"/v1/orders/{o['id']}/reorder", "customer", {"cart_only": True})
    same = [(x["item_id"], x["quantity"]) for x in again["lines"]]
    check("the same again is one tap", same == [(DODO, 1)] and again["missing"] == [], again)
    call("POST", f"/v1/orders/{o['id']}/cancel", "customer", {"reason": "E2E check"})

    url = f"/v1/partner/restaurants/{JJ}/accepting"
    paused = call("PUT", url, "kitchen", {"accepting": False, "minutes": 15})
    try:
        card = call("GET", f"/v1/restaurants/{JJ}")["restaurant"]
        body = {"restaurant_id": JJ, "lines": ONE_DODO, "delivery_address": ADDRESS}
        refused = call("POST", "/v1/quotes", "customer", body, expect=409)
        check(
            "a shop that takes a break says until when, and takes no orders",
            paused["paused_until"] and card["paused_until"] and not card["is_accepting_orders"],
            (card["paused_until"], refused["error"]["message"]),
        )
    finally:
        call("PUT", url, "kitchen", {"accepting": True})
    notices = call("GET", "/v1/me/notifications", "customer", params={"app": "customer"})
    check("the customer finds what they were told", notices and notices[0]["title"], notices[:1])
    left = call("POST", "/v1/me/notifications/read", "customer", {"app": "customer"})
    check("and it can be read", left["unread"] == 0, left)


@flow
def stock_and_records() -> None:
    """What the shop has left, how shops and riders are doing, and what the team sees of it"""
    stock = f"/v1/partner/restaurants/{JJ}/items/{MOIMOI}/stock"
    call("PUT", stock, "kitchen", {"left": 2})
    try:
        body = {
            "restaurant_id": JJ,
            "lines": [{"item_id": MOIMOI, "quantity": 3}],
            "delivery_address": ADDRESS,
        }
        r = call("POST", "/v1/quotes", "customer", body, expect=409)
        check("nobody orders more than there is", r["error"]["details"]["left"] == 2, r)
        o = cooking(lines=[{"item_id": MOIMOI, "quantity": 2}])
        menu = call("GET", f"/v1/restaurants/{JJ}")
        item = next(i for s in menu["sections"] for i in s["items"] if i["id"] == MOIMOI)
        check("the last one sold takes it off the menu", item["is_available"] is False, item)
        call(
            "POST",
            f"{base_of(o['id'])}/reject",
            "kitchen",
            {"reason": "E2E check: closing early"},
            expect=(200, 409),
        )
    finally:
        call("PUT", stock, "kitchen", {"left": None})
        path = f"/v1/partner/restaurants/{JJ}/items/{MOIMOI}/availability"
        call("PATCH", path, "kitchen", {"available": True})
    figures = call("GET", f"/v1/partner/restaurants/{JJ}/analytics", "owner", params={"days": 30})
    counted = figures["orders"]
    check(
        "the shop sees how it is doing",
        counted["received"] >= counted["accepted"] > 0 and 0 <= figures["acceptance_rate"] <= 1,
        counted,
    )
    record = call("GET", f"/v1/admin/restaurants/{JJ}/record", "admin", params={"days": 30})
    check("the team sees why", set(record["reliability"]) >= {"score", "parts"}, record["reliability"])
    if record["counted"]:
        path = f"/v1/admin/orders/{record['counted'][0]['order_id']}/score-exclusion"
        call("PUT", path, "admin", {"excluded": True, "reason": "E2E check: it was not the shop"})
        less = call("GET", f"/v1/admin/restaurants/{JJ}/record", "admin", params={"days": 30})
        was, now = record["figures"]["orders"]["not_counted"], less["figures"]["orders"]["not_counted"]
        check("what was not its fault is left out", now == was + 1, (was, now))
        call("PUT", path, "admin", {"excluded": False})
    mine = call("GET", "/v1/rider/record", "rider1", params={"days": 30})
    theirs = call("GET", f"/v1/admin/riders/{RIDERS['rider1']}/record", "admin", params={"days": 30})
    check(
        "a rider and the team see the same figures",
        (mine["offers"], mine["delivered"]) == (theirs["offers"], theirs["delivered"]),
        (mine, theirs),
    )


@flow
def people_and_money() -> None:
    """The Command Centre: finding a customer, blocking and unblocking, who works here, and a day's money that adds up"""
    o = paid_order("friend", lines=ONE_DODO)
    found = call("POST", "/v1/admin/customers/search", "support", {"q": o["short_code"]})
    check("a customer is found by the code of their order", len(found) == 1, found)
    page = f"/v1/admin/customers/{found[0]['uid']}"
    check("with their orders", o["id"] in [x["id"] for x in call("GET", page, "support")["orders"]])
    call("PUT", f"{page}/blocked", "support", {"blocked": True, "reason": "E2E check"}, expect=403)
    call("PUT", f"{page}/blocked", "admin", {"blocked": True, "reason": "E2E check: three false claims"})
    try:
        q = quote("friend", lines=ONE_DODO)
        r = call("POST", "/v1/orders", "friend", {"quote_id": q["id"]}, expect=403, idem=True)
        check(
            "a blocked customer places no new orders, and reads why",
            r["error"]["code"] == "account_blocked",
            r,
        )
        check(
            "the order they paid for goes on",
            get_order(o["id"], "friend")["status"] == "submitted_to_restaurant",
        )
    finally:
        call("PUT", f"{page}/blocked", "admin", {"blocked": False, "reason": "E2E check: cleared up"})
    call("POST", f"{base_of(o['id'])}/reject", "kitchen", {"reason": "E2E check: closing early"})

    for who in ("admin", "support"):
        call("GET", "/v1/me", who)  # they open the Command Centre
    team = call("GET", "/v1/admin/team", "admin")
    check("administrators see who works here", any("super_admin" in x["roles"] for x in team), team)
    call("GET", "/v1/admin/team", "support", expect=403)

    today = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 3600))  # Lagos is an hour ahead
    day = {"from": today, "to": today}
    report = call("GET", "/v1/admin/reports/money", "finance", params=day)
    owed = report["owed_change"]
    out = report["refunded_kobo"] + report["provider_fees_kobo"] + report["paid_out_kobo"]
    kept = report["result_kobo"] + report["vat_kobo"] + sum(owed.values())
    check("what came in is what went out, is owed or is ours", report["received_kobo"] - out == kept, report)
    checked = call("POST", "/v1/admin/checks", "finance", {"day": today}, expect=(200, 201, 409, 422))
    check("a day can be compared with the payment provider", checked, checked)
    ledger_balanced()


@flow
def admin_console() -> None:
    """Command Centre: every admin view loads for the right role"""
    views = {
        "admin": [
            "overview",
            "analytics",
            "orders",
            "riders",
            "riders/live",
            "restaurants",
            "applications",
            "refunds",
            "payments",
            "audit",
            "flags",
            "growth",
            "hubs",
            "vouchers",
            "config/pricing",
            "config/logistics",
            "maps/status",
        ],
        "finance": ["ledger", "settlements", "payouts", "carriers/balances"],
        "support": ["support/tickets", "emergencies"],
    }
    failures = []
    for who, paths in views.items():
        for path in paths:
            try:
                call("GET", f"/v1/admin/{path}", who)
            except Fail as exc:
                failures.append(str(exc)[:200])
    check(f"{sum(map(len, views.values()))} admin views load", not failures, failures)
    oid = STATE.get("completed_order")
    if oid:
        full = call("GET", f"/v1/admin/orders/{oid}", "admin")
        check("admin sees the full order with its settlement", full, list(full)[:8])


@flow
def open_or_closed() -> None:
    """The Command Centre's switch for pharmacies: closing them works at once, and so does opening them"""

    def switch(key: str, on: bool, **kw: Any) -> Any:
        return call("PUT", f"/v1/admin/flags/{key}", "admin", {"enabled": on}, **kw)

    flags = call("GET", "/v1/admin/flags", "admin")
    check(
        "every switch does something",
        set(flags) == {"pharmacies"},
        list(flags),
    )
    switch("ai_concierge", False, expect=404)
    call("PUT", "/v1/admin/flags/pharmacies", "support", {"enabled": False}, expect=403)
    try:
        switch("pharmacies", False)
        listed = call("GET", "/v1/restaurants", params={"vertical": "pharmacy", "city": "lagos"})
        pharmacy = next(s for s in call("GET", "/v1/services") if s["id"] == "pharmacy")
        check(
            "closed pharmacies are listed nowhere and marked as coming soon",
            items_of(listed) == [] and pharmacy.get("coming_soon") and not pharmacy["available"],
            pharmacy,
        )
        call("GET", "/v1/restaurants/p-carefirst", expect=404)
        refused = call(
            "POST",
            "/v1/quotes",
            "customer",
            {
                "restaurant_id": "p-carefirst",
                "lines": [{"item_id": "cf-paracetamol-12", "quantity": 2}],
                "fulfillment": "delivery",
                "delivery_address": ADDRESS,
            },
            expect=409,
        )
        check("nor can anything be ordered from one", "not open" in str(refused), refused)
    finally:
        switch("pharmacies", True)
    check("they are open again", call("GET", "/v1/restaurants/p-carefirst"))


@flow
def promo_code() -> None:
    """A promo code: the team makes it, a customer pays less with it, Yummy Chops bears the cost, then it is off. One that
    counts once counts once per phone number, whatever account somebody orders with"""
    code = f"E2E{uuid.uuid4().hex[:6].upper()}"
    path = f"/v1/admin/vouchers/{code}"
    rules = {"kind": "fixed", "value": 50_000, "min_subtotal_kobo": 300_000, "per_customer_limit": 5}
    call("PUT", "/v1/admin/vouchers/TWO%20WORDS", "admin", rules, expect=422)
    call("PUT", path, "support", rules, expect=403)
    call("PUT", path, "admin", rules)
    full = quote(fulfillment="pickup")["breakdown"]
    mine = f"+23480{uuid.uuid4().int % 10**8:08d}"  # nobody has ordered with this one
    o = paid_order(fulfillment="pickup", voucher_code=code, number=mine)
    less = o["breakdown"]
    check(
        "the customer pays exactly N500 less",
        less["discount_kobo"] == 50_000 and full["total_kobo"] - less["total_kobo"] == 50_000,
        less,
    )
    used = next(v for v in call("GET", "/v1/admin/vouchers", "admin") if v["code"] == code)["used_count"]
    check("the Command Centre counts it as used once", used == 1, used)

    once = {"fulfillment": "pickup", "voucher_code": f"{code}X"}
    call("PUT", f"{path}X", "admin", rules | {"per_customer_limit": 1})
    first, _ = place(number=mine, **once)
    again = {"quote_id": quote("friend", **once)["id"], "channel": "web"}
    no = call("POST", "/v1/orders", "friend", again | {"contact_phone": mine}, expect=422, idem=True)
    check("one that counts once is refused for the same number and another account", "already" in str(no), no)
    call("POST", f"/v1/orders/{first['id']}/cancel", "customer", {"reason": "E2E check: plans changed"})
    second, _ = place("friend", number=mine, **once)
    check("called off, that order gives it back", second["breakdown"]["discount_kobo"] == 50_000, second)
    call("POST", f"/v1/orders/{second['id']}/cancel", "friend", {"reason": "E2E check: plans changed"})
    call("PUT", f"{path}X", "admin", rules | {"is_active": False})
    call("PUT", path, "admin", {**rules, "is_active": False})
    body = {
        "restaurant_id": JJ,
        "lines": JJ_LINES,
        "fulfillment": "pickup",
        "voucher_code": code,
    }
    refused = call("POST", "/v1/quotes", "customer", body, expect=422)
    check("switched off, it is refused at once", "no longer active" in str(refused), refused)
    base = f"/v1/partner/restaurants/{JJ}/orders/{o['id']}"
    shop_step(base, "accept", "kitchen", {"prep_minutes": 10})
    shop_step(base, "ready", "owner")
    codes = call("GET", f"/v1/orders/{o['id']}/codes", "customer")
    done = call("POST", f"{base}/handover", "owner", {"code": codes["pickup_code"]})
    share = (done.get("settlement") or {}).get("restaurant_earning_kobo") or done.get(
        "restaurant_earning_kobo"
    )
    expected = less["subtotal_kobo"] * 85 // 100
    check("the shop still gets its full share", share in (None, expected), (share, expected))
    ledger_balanced()


@flow
def access_control() -> None:
    """Access control: anonymous users, other customers, kitchens and riders only see what they should"""
    oid = STATE.get("completed_order") or "missing"
    call("POST", "/v1/quotes", None, {}, expect=401)
    call("GET", f"/v1/orders/{oid}", "friend", expect=(403, 404))
    call("GET", f"/v1/partner/restaurants/{JJ}/orders", "customer", expect=403)
    call("GET", "/v1/admin/ledger", "customer", expect=403)
    call("GET", "/v1/admin/ledger", "kitchen", expect=403)
    call("GET", "/v1/admin/orders", "rider1", expect=403)
    for path in (
        "alerts",
        "refunds",
        "support/tickets",
        "checks",
        "team",
        "config/operations",
        "customers/demo-rider-1",
    ):
        for who in ("customer", "owner", "rider1"):
            call("GET", f"/v1/admin/{path}", who, expect=403)
    call("PUT", "/v1/admin/config/operations", "finance", {}, expect=403)
    call("POST", "/internal/jobs/sweep", "admin", {}, expect=(401, 403))
    call(
        "POST",
        f"/v1/partner/restaurants/{JJ}/items",
        "kitchen",
        {"category_id": "x", "name": "x", "price_kobo": 1},
        expect=(403, 422),
    )
    check("every forbidden request is refused", True)


@flow
def gudy_assistant() -> None:
    """Yummy, the AI assistant: answers a food request for the signed-in customer"""
    check("Yummy service healthy", call("GET", f"{AGENTS}/health"))
    chat = call(
        "POST",
        f"{AGENTS}/v1/chat",
        "customer",
        {"message": "I want jollof rice delivered to Lekki", "channel": "app"},
    )
    text = str(chat)
    check(
        "Yummy replies with suggestions",
        len(text) > 40 and ("jollof" in text.lower() or "restaurant" in text.lower()),
        text[:400],
    )
    STATE["gudy_thread"] = chat.get("thread_id")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    wanted = set(sys.argv[1:])
    ensure_accounts()
    open_all_day(JJ, "owner")
    try:
        run(wanted)
    finally:
        restore_hours()
        park_extra_riders()
    failed = [r for r in RESULTS if not r[2]]
    print(f"\n{len(RESULTS) - len(failed)} passed, {len(failed)} failed")
    for journey, name, _, detail in failed:
        print(f"  - {journey}: {name} :: {detail[:300]}")
    return 1 if failed else 0


def run(wanted: set[str]) -> None:
    for fn in FLOWS:
        if wanted and fn.__name__ not in wanted:
            continue
        CURRENT[0] = fn.__name__
        print(f"\n== {fn.__doc__}", flush=True)
        try:
            fn()
        except Fail as exc:
            if not RESULTS or RESULTS[-1][0] != fn.__name__ or RESULTS[-1][2]:
                RESULTS.append((fn.__name__, "request failed", False, str(exc)))
                print(f"  FAIL {exc}", flush=True)
        except Exception as exc:  # report and keep going with the next journey
            RESULTS.append((fn.__name__, "crashed", False, repr(exc)))
            print(f"  CRASH {exc!r}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
