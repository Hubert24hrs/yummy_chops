"""Yummy for our own people (ADR-0041 to 0043): the refunds that wait for somebody, how one customer has ordered (found by the
code of an order, never by who they are), how a shop is doing, and what the overview was silent about. Each role sees what the
API shows it. Also without a model."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from gudmeal_api.ledger.tables import RefundRecord
from gudmeal_api.security.rbac import ROLE_PERMISSIONS, Permission, Role
from sqlalchemy import update

from conftest import TOKENS
from gudmeal_agents.agents import AGENTS, BASE_RULES, allowed_agents, keyword_route
from gudmeal_agents.api_client import ApiError, GudMealApi
from gudmeal_agents.identity import Caller
from gudmeal_agents.main import build_registry
from gudmeal_agents.offline import _TEAM_MAY_ASK, render
from gudmeal_agents.tools.customer import lagos_time
from gudmeal_agents.tools.operations import (
    AnalyticsArgs,
    NoArgs,
    ShopRecordArgs,
    get_admin_overview,
    get_restaurant_analytics,
    get_shop_record,
    list_pending_refunds,
)
from gudmeal_agents.tools.registry import ToolError
from test_gudy import first_step
from test_refunds import being_checked, called_off
from test_reliable_orders import SHOP, ask, chat, get, placed, shop, why_not
from test_requests import by_our_team, delivered, sent
from test_shops import HERE, NAME, does
from test_sold_out import CHAPMAN, accepted, gone

TEAM = {"support_agent", "operations_manager", "finance_manager", "marketing_manager", "super_admin"}
OTHERS = {"customer", "rider", "restaurant_owner", "restaurant_manager", "restaurant_staff"}
WHO = {name: Caller(uid=p.uid, roles=p.roles, name=p.name) for name, (_, p) in TOKENS.items()}


# --------------------------------------------------------------------------------------------------- helpers
async def now_it_is(stack, order_id: str, **changes: Any) -> None:
    """What the payment provider made of an order's refund."""
    async with stack["container"].db.transaction() as s:
        await s.execute(update(RefundRecord).where(RefundRecord.order_id == order_id).values(**changes))


async def told(stack, tool: str, args: dict | None = None, who: str = "ops", agent: str = "admin") -> Any:
    _, [said] = await ask(stack, tool, args or {}, who=who, agent=agent)
    return said["data"]


def nobody_named(data: Any) -> None:
    """Who a customer is, and where their money goes, are on the pages of the Command Centre."""
    text = json.dumps(data, ensure_ascii=False)
    for private in ("Ada", "Bayo", "+234", "803000000", "cust-1", "cust-2", "Bisola", "GTBank"):
        assert private not in text, private


# ------------------------------------------------------------------------------------------------- refunds
async def test_the_refunds_that_need_somebody(stack):
    undecided = await being_checked(stack)
    no_account = await called_off(stack, channel="bank_transfer")
    failed, on_its_way = await called_off(stack), await called_off(stack)
    said = "provider error: account closed, call +234 803 123 4567"
    long_ago = datetime.now(UTC) - timedelta(days=2)
    await now_it_is(stack, failed["id"], status="failed", provider_note=said, created_at=long_ago)
    await now_it_is(stack, on_its_way["id"], status="processing", sent_to="GTBank ••••1234")

    answers = [
        await told(stack, "list_pending_refunds", who=who, agent=agent)
        for who, agent in (("support", "payment"), ("ops", "admin"), ("finance", "admin"))
    ]
    assert answers[0] == answers[1] == answers[2]
    data = answers[0]
    counts = {k: v for k, v in data.items() if k != "refunds"}
    assert counts == {"to_decide": 1, "need_bank_details": 1, "did_not_go_through": 1, "on_their_way": 1}
    # The one that has waited longest comes first, and one that is on its way needs nobody.
    assert [r["order_id"] for r in data["refunds"]] == [failed["id"], undecided["id"], no_account["id"]]
    first, second, third = data["refunds"]
    assert first["order_code"] == failed["short_code"] and first["stands"] == "did not go through"
    assert first["what_went_wrong"] == "provider error: account closed, call …"
    assert first["asked_for"] == lagos_time(long_ago.isoformat())
    assert second["amount"] == "₦3,000" and second["stands"] == "waits for a decision"
    assert second["asked_for_by"] == "Sade" and second["why"]
    assert third["stands"] == "needs the customer's bank details" and "what_went_wrong" not in third
    assert third["why"] == "Cancelled before the shop accepted"
    nobody_named(data)


async def test_no_refund_waits(stack):
    data = await told(stack, "list_pending_refunds")
    assert data == {
        "to_decide": 0,
        "need_bank_details": 0,
        "did_not_go_through": 0,
        "on_their_way": 0,
        "refunds": [],
    }


async def test_a_long_list_and_orders_that_can_not_be_read():
    """The API gives no more than 100 of a kind, and an order's code is extra."""
    now = datetime.now(UTC)

    class Api:
        async def get(self, path: str, status: str | None = None) -> Any:
            if path.startswith("/v1/orders/"):
                if path.endswith("0"):
                    raise ApiError(404, "not_found", "Order not found")
                return {"short_code": f"CODE{path[-2:]}"}
            many = {"requested": 100, "processing": 60, "approved": 60}.get(status or "", 0)
            row = {"amount_kobo": 100_000, "reason": "Ring 0803 123 4567", "status": status}
            return [
                {
                    **row,
                    "order_id": f"o{i}" if i else None,
                    "created_at": (now - timedelta(minutes=i)).isoformat(),
                }
                for i in range(many)
            ]

    data = (await list_pending_refunds(NoArgs(), SimpleNamespace(api=Api()))).data
    assert data["to_decide"] == "100 or more" and data["on_their_way"] == "100 or more"
    assert [r["order_id"] for r in data["refunds"]] == [f"o{i}" for i in range(99, 79, -1)]
    assert "order_code" not in next(r for r in data["refunds"] if r["order_id"] == "o90")
    assert data["refunds"][0] == {
        "amount": "₦1,000",
        "stands": "waits for a decision",
        "why": "Ring …",
        "asked_for": lagos_time((now - timedelta(minutes=99)).isoformat()),
        "order_code": "CODE99",
        "order_id": "o99",
    }


# --------------------------------------------------------------------------------------- one customer, one shop
async def test_how_a_customer_has_ordered_by_the_code_of_an_order(stack):
    order = await delivered(stack)
    cancelled = await called_off(stack)
    ticket = await sent(stack, "damaged", "It was all over the bag", order_id=order["id"])
    data = await told(stack, "get_customer_figures", {"order_code": f"#{order['short_code'].lower()}"})
    assert {k: data[k] for k in ("order_code", "orders", "completed", "called_off_by_the_customer")} == {
        "order_code": order["short_code"],
        "orders": 2,
        "completed": 1,
        "called_off_by_the_customer": 1,
    }
    assert data["blocked"] is False and data["requests"] == 1 and data["refunds"] == 1
    [request], [refund] = data["latest_requests"], data["latest_refunds"]
    assert (request["reference"], request["status"]) == (ticket["reference"], "open")
    assert refund["stands"] == "was paid back" and refund["order_code"] == cancelled["short_code"]
    nobody_named(data)

    why = {"blocked": True, "reason": "Never at the door, also not under 0803 000 0009"}
    await does(stack, "PUT", "/v1/admin/customers/cust-1/blocked", why, "ops")
    data = await told(
        stack, "get_customer_figures", {"order_code": order["short_code"]}, who="support", agent="support"
    )
    assert data["blocked"]["why"] == "Never at the door, also not under …" and data["blocked"]["since"]


async def test_a_name_is_not_the_code_of_an_order(stack):
    """The API also looks for names: whoever is called like that must not be shown as the customer of an order."""
    await does(stack, "PATCH", "/v1/me/profile", {"display_name": "Bassey Ekpo"}, "customer2")
    await placed(stack, who="customer2")
    named = await does(stack, "POST", "/v1/admin/customers/search", {"q": "BASSEY"}, "support")
    assert [c["uid"] for c in named] == ["cust-2"]
    for code in ("BASSEY", "K7M2QX"):
        message = why_not(
            *await ask(stack, "get_customer_figures", {"order_code": code}, who="ops", agent="admin")
        )
        assert message.startswith(f"No customer has {code} among their latest orders. The Customers page")
        assert "Ekpo" not in message
    # Nobody is looked up by a name, a number or an address.
    for private in ("Bassey Ekpo", "+2348030000001", "ada@example.com"):
        _, said = await ask(stack, "get_customer_figures", {"order_code": private}, who="ops", agent="admin")
        assert said[-1]["error"]["code"] == "invalid_arguments", private


async def test_how_a_shop_is_doing(stack):
    turned_down = await placed(stack)
    await shop(stack, turned_down["id"], "reject", reason="The kitchen is closed")
    order = await delivered(stack)
    await sent(stack, "missing_item", "No drinks", order_id=order["id"], lines=[{"line": 1, "quantity": 1}])
    record = await does(stack, "GET", f"/v1/admin/restaurants/{HERE}/record?days=7", who="ops")
    data = await told(stack, "get_shop_record", {"shop": "jollof junction", "days": 7})
    assert (data["shop"], data["area"], data["status"], data["days"]) == (NAME, "Lekki Phase 1", "active", 7)
    assert data["orders"] == record["figures"]["orders"] and data["orders"]["rejected"] == 1
    assert data["acceptance_rate"] == f"{round(record['figures']['acceptance_rate'] * 100)}%"
    assert data["score_out_of_100"] == f"None yet: that takes {record['rules']['min_orders']} orders"
    assert data["why_orders_were_called_off"] == [{"text": "The kitchen is closed", "count": 1}]
    assert data["complaints"] == {"missing item": 1}
    assert (data["rating"], data["ratings"]) == (record["rating"], record["rating_count"])
    counted = {o["order_code"]: o["why"] for o in data["orders_that_count_against_it"]}
    assert counted[turned_down["short_code"]] == "It did not take the order. The kitchen is closed"
    nobody_named(data)


async def test_which_shop_is_meant(stack):
    async def asked(name: str) -> str:
        return why_not(*await ask(stack, "get_shop_record", {"shop": name}, who="ops", agent="admin"))

    assert await asked("Mama Put") == "There is no shop called “Mama Put”. Check its name"
    which = await asked("kitchen")
    assert which.startswith("“kitchen” can be more than one shop: ") and which.endswith(". Which one?")
    assert "Mama Ayo's Kitchen (Yaba)" in which and "Coal City Kitchen (" in which
    assert (await told(stack, "get_shop_record", {"shop": "kitchen Yaba"}))["shop"] == "Mama Ayo's Kitchen"


async def test_a_score_and_an_order_that_was_left_out():
    record = {
        "restaurant": {"id": "r1", "name": "Mama Put", "status": "suspended"},
        "days": 30,
        "figures": {"orders": {"received": 12}, "acceptance_rate": 0.916, "late_rate": None, "reasons": []},
        "reliability": {"score": 71, "orders": 12, "parts": {}},
        "rules": {"min_orders": 10},
        "complaints": {},
        "rating": 0.0,
        "rating_count": 0,
        "counted": [
            {"code": "K7M2QX", "text": ["It was late"], "reason": None, "not_counted": {"reason": "Flood"}}
        ],
    }

    class Api:
        async def get(self, path: str, **_: Any) -> Any:
            return record if path.endswith("/record") else [{"id": "r1", "name": "Mama Put", "area": "Yaba"}]

    data = (await get_shop_record(ShopRecordArgs(shop="mama put"), SimpleNamespace(api=Api()))).data
    assert data == {
        "shop": "Mama Put",
        "area": "Yaba",
        "status": "suspended",
        "days": 30,
        "score_out_of_100": 71,
        "orders": {"received": 12},
        "acceptance_rate": "92%",
        "orders_that_count_against_it": [{"order_code": "K7M2QX", "why": "It was late", "left_out": True}],
    }


async def test_a_shop_sees_its_own_figures_and_never_a_score(stack):
    order, now = await accepted(stack), datetime.now(UTC)
    done = {"status": "completed", "ready_at": now, "completed_at": now}
    await stack["container"].repos.orders.update(order["id"], done)
    review = {"food_rating": 4, "comment": "Hot and tasty. Call me on 0803 123 4567"}
    await does(stack, "POST", f"/v1/orders/{order['id']}/review", review)
    figures = await does(stack, "GET", f"{SHOP}/analytics?days=7", who="owner")
    data = await told(stack, "get_restaurant_analytics", {"days": 7}, who="owner", agent="analytics")
    assert data["orders"] == figures["orders"] and data["orders_completed"] == 1
    assert [data[f"{rate}_rate"] for rate in ("acceptance", "keeping", "late", "correct")] == [
        "100%",
        "100%",
        "0%",
        "100%",
    ]
    assert data["latest_reviews"] == [{"stars": 4, "comment": "Hot and tasty. Call me on …"}]
    assert "score" not in json.dumps(data) and "reliability" not in json.dumps(data)


async def test_older_answers_without_the_new_figures():
    old = {
        "period_days": 14,
        "orders_total": 2,
        "orders_completed": 1,
        "gross_sales_kobo": 1_600_000,
        "commission_kobo": 240_000,
        "net_earnings_kobo": 1_360_000,
        "average_order_kobo": 1_600_000,
        "avg_prep_minutes": 12.0,
        "top_items": [],
        "series": [],
        "acceptance_rate": 0.5,
        "forecast_next_7_days_orders": 2,
    }
    overview = {
        "orders_today": 2,
        "active_orders": 1,
        "gmv_today_kobo": 0,
        "platform_revenue_today_kobo": 0,
        "riders_online": 0,
        "riders_busy": 0,
        "pending_applications": 0,
        "open_tickets": 3,
        "pending_refunds": 0,
        "flagged_payments": 0,
        "orders_by_status": {},
    }

    class Api:
        async def get(self, path: str, **_: Any) -> Any:
            return overview if path.endswith("overview") else old

    ctx = SimpleNamespace(
        api=Api(), caller=Caller(uid="o", roles=frozenset(), restaurant_roles={"r1": "owner"})
    )
    data = (await get_restaurant_analytics(AnalyticsArgs(), ctx)).data
    assert data["acceptance_rate"] == "50%" and data["net_earnings"] == "₦13,600"
    assert data["minutes_to_prepare"] == 12.0
    assert not {"orders", "late_rate", "complaints", "rating", "latest_reviews"} & set(data)
    data = (await get_admin_overview(NoArgs(), ctx)).data
    assert data["waiting_for_a_rider"] == [] and data["open_tickets"] == 3
    assert "average_minutes_today" not in data and data["overdue_tickets"] is None
    assert "Waiting for us: requests: 3." in render("get_admin_overview", data, "en")


# ----------------------------------------------------------------------------------- the overview and the alerts
async def test_the_overview_says_what_waits(stack):
    late = await sent(stack, "other", "Do you deliver to Epe?")
    long_ago = datetime.now(UTC) - timedelta(days=3)
    waits = {"waits_since": long_ago, "created_at": long_ago}
    await stack["container"].repos.tickets.update(late["id"], waits)
    await called_off(stack, channel="bank_transfer")
    order = await accepted(stack)
    since = datetime.now(UTC) - timedelta(minutes=9)
    await stack["container"].repos.orders.update(order["id"], {"search_since": since})
    for who in ("support", "ops", "finance"):
        data = await told(stack, "get_admin_overview", who=who)
        assert (data["open_tickets"], data["overdue_tickets"]) == (1, 1)
        assert (data["pending_refunds"], data["stopped_refunds"]) == (0, 1)
        assert data["waiting_for_a_rider"] == [
            {"order_code": order["short_code"], "shop": NAME, "since": lagos_time(since.isoformat())}
        ]
        assert set(data["average_minutes_today"]) <= {"accept", "prep", "find_rider", "delivery"}


async def test_an_alert_keeps_the_numbers_that_a_rider_wrote_to_itself(stack):
    incident = {"title": "Rider stuck", "description": "Ring me: 0803 123 4567", "priority": "urgent"}
    await does(stack, "POST", "/v1/admin/incidents", incident, "ops")
    [alert] = (await told(stack, "list_open_alerts"))["alerts"]
    assert alert["text"].endswith("Ring me: …")


async def test_the_alert_about_requests_for_somebody_senior(offline_stack):
    """One for all of them, and without an order: which ones they are is in the list of requests."""
    stack = offline_stack
    asked = await sent(stack, "other", "Nobody has answered me")
    gone_up = {"status": "escalated", "escalated_at": datetime.now(UTC) - timedelta(hours=2)}
    await stack["container"].repos.tickets.update(asked["id"], gone_up)
    await stack["container"].watch.run()
    alerts = (await chat(stack, "any alerts?", who="ops"))["reply"]
    assert "• Requests wait for somebody senior (high, 12" in alerts and asked["reference"] in alerts
    assert "list_open_tickets" in build_registry().get("list_open_alerts").description
    assert asked["reference"] in (await chat(stack, "escalated requests", who="ops"))["reply"]


# ------------------------------------------------------------------------------------------------ who may use what
def test_each_role_has_the_tools_that_the_api_lets_it_use():
    registry = build_registry()
    needs = {
        "list_pending_refunds": Permission.REFUNDS_REQUEST,
        "get_admin_overview": Permission.ORDERS_READ_ALL,
        "get_customer_figures": Permission.USERS_READ,
        "list_open_tickets": Permission.SUPPORT_MANAGE,
        "get_shop_record": Permission.RESTAURANTS_MANAGE,
        "get_available_riders": Permission.RIDERS_MANAGE,
        "list_vouchers": Permission.PROMOTIONS_MANAGE,
        "get_admin_analytics": Permission.ANALYTICS_READ,
    }
    for tool, permission in needs.items():
        spec = registry.get(tool)
        allowed = {r for r in TEAM | OTHERS if spec.permitted(Caller(uid="x", roles=frozenset({r})))}
        assert allowed == {r.value for r, may in ROLE_PERMISSIONS.items() if permission in may}, tool
        assert not spec.mutating and not spec.requires_approval, tool
    # Whoever has the agent for our team has something to ask it for.
    for role in TEAM:
        caller = Caller(uid="x", roles=frozenset({"customer", role}))
        has = bool(registry.available(list(AGENTS["admin"].tools), caller))
        assert has == ("admin" in allowed_agents(caller)) == (role != Role.MARKETING_MANAGER), role


async def test_nobody_else_gets_them(stack):
    for who in ("customer", "owner", "marketing"):
        for tool, args in (
            ("list_pending_refunds", {}),
            ("get_customer_figures", {"order_code": "K7M2QX"}),
            ("get_shop_record", {"shop": NAME}),
            ("get_admin_overview", {}),
        ):
            for agent in ("admin", "payment", "support", "analytics"):
                _, said = await ask(stack, tool, args, who=who, agent=agent)
                assert said[-1]["error"]["code"] in ("permission_denied", "unknown_tool"), (who, tool, agent)
    # Our people for requests have no page of a shop's record either.
    _, said = await ask(stack, "get_shop_record", {"shop": NAME}, who="support", agent="admin")
    assert said[-1]["error"]["code"] == "permission_denied"


def test_the_agent_for_our_team_only_reads_and_knows_its_tools():
    spec = AGENTS["admin"]
    for word in (
        "list_pending_refunds",
        "list_open_tickets",
        "get_customer_figures",
        "get_shop_record",
        "overdue",
    ):
        assert word in spec.instructions, word
    assert "never ask for them here" in spec.instructions and "You can only read" in spec.instructions
    assert "their role doesn't show them that" in spec.instructions


# ------------------------------------------------------------------------------------------- the kitchen's list
async def test_the_kitchen_hears_that_the_customer_is_choosing(stack):
    async def kitchen() -> list[dict[str, Any]]:
        return (await told(stack, "list_restaurant_orders", who="owner", agent="restaurant"))["orders"]

    new = await placed(stack)
    [row] = await kitchen()
    assert "can_report_sold_out" not in row  # nobody has taken it yet
    await shop(stack, new["id"], "accept", prep_minutes=45)
    order = await accepted(stack, CHAPMAN, {"item_id": "jj-ofada", "quantity": 1})
    before = await kitchen()
    assert [row["order_id"] for row in before] == [order["id"], new["id"]]  # what is due first
    assert all(row["can_report_sold_out"] for row in before)

    await gone(stack, order, CHAPMAN["item_id"])
    seen = next(o for o in await does(stack, "GET", f"{SHOP}/orders", who="owner") if o["id"] == order["id"])
    listed = await kitchen()
    assert listed[0]["customer_is_choosing"] == [seen["changes"][0]["text"]]
    assert "what to do about 2 × Chapman" in listed[0]["customer_is_choosing"][0]
    # The rest of it is still made, and is still due first.
    assert [row["order_id"] for row in listed] == [order["id"], new["id"]]
    assert listed[0]["ready_by"] == before[0]["ready_by"] and "customer_is_choosing" not in listed[1]

    path = f"/v1/orders/{order['id']}/changes/{seen['changes'][0]['id']}"
    await does(stack, "POST", path, {"answer": "remove"})
    listed = await kitchen()
    assert "customer_is_choosing" not in listed[0] and len(listed[0]["items"]) == 1


def test_the_kitchen_is_not_told_to_turn_an_order_down_for_one_thing():
    said = " ".join(AGENTS["restaurant"].instructions.split())
    assert "and can_report_sold_out is true, don't turn the order down" in said
    assert "'Something is sold out'" in said  # the button in apps/partner


# ------------------------------------------------------------------------------------------------ without a model
ASKED = [
    ("any alerts?", "list_open_alerts", {}),
    ("which refunds are waiting?", "list_pending_refunds", {}),
    ("refunds wey nobody don decide", "list_pending_refunds", {}),
    ("show me the refunds that need bank details", "list_pending_refunds", {}),
    ("open requests", "list_open_tickets", {}),
    ("which tickets are overdue?", "list_open_tickets", {}),
    ("HELP-7K2M9Q", "list_open_tickets", {"number": "HELP-7K2M9Q"}),
    ("what does the customer in help 7k2m9q say?", "list_open_tickets", {"number": "HELP-7K2M9Q"}),
    ("which riders are online?", "get_available_riders", {}),
    ("overview please", "get_admin_overview", {}),
    ("how are we doing today?", "get_admin_overview", {}),
    ("which orders are waiting for a rider?", "get_admin_overview", {}),
    ("how many applications are there?", "get_admin_overview", {}),
    ("how often did the customer of order K7M2QX order?", "get_customer_figures", {"order_code": "K7M2QX"}),
    ("customer of order KMNPQR", "get_customer_figures", {"order_code": "KMNPQR"}),
    ("is the customer behind #k7m2qx blocked?", "get_customer_figures", {"order_code": "K7M2QX"}),
    ("where is the refund of order K7M2QX?", "get_customer_figures", {"order_code": "K7M2QX"}),
    ("how is Jollof Junction doing?", "get_shop_record", {"shop": "jollof junction"}),
    (
        "how is Mama Ayo's Kitchen doing this week?",
        "get_shop_record",
        {"shop": "mama ayo's kitchen", "days": 7},
    ),
    ("how reliable is Suya Lane lately?", "get_shop_record", {"shop": "suya lane"}),
    ("record of Suya Lane for the last 14 days", "get_shop_record", {"shop": "suya lane", "days": 14}),
]


def tools_of(who: str, agent: str) -> set[str]:
    return {t.name for t in build_registry().available(list(AGENTS[agent].tools), WHO[who])}


@pytest.mark.parametrize(("message", "tool", "args"), ASKED)
async def test_what_our_people_ask_without_a_model(message, tool, args):
    agent = keyword_route(message, WHO["ops"]).agent
    first = await first_step(message, agent, tools=tools_of("ops", agent))
    assert [(c["name"], c["args"]) for c in first.tool_calls] == [(tool, args)]


@pytest.mark.parametrize("message", [m for m, _, _ in ASKED if "7k2m9q" not in m.lower()])
async def test_a_customer_who_writes_the_same_gets_none_of_it(message):
    agent = keyword_route(message, WHO["customer"]).agent
    assert agent != "admin"
    first = await first_step(message, agent, tools=tools_of("customer", agent))
    assert not {c["name"] for c in first.tool_calls} & {tool for _, tool, _ in ASKED}


@pytest.mark.parametrize(
    ("message", "tool"),
    [
        ("where is my refund?", "get_order_status"),
        ("when will I get my refund", "get_order_status"),
        ("what about my request HELP-7K2M9Q?", "get_my_requests"),
        ("what about my request?", "get_my_requests"),
        ("where is my order?", "get_delivery_tracking"),
        ("my order is stuck", "get_order_status"),
        ("my rice was missing", "list_my_orders"),
        ("I want to open a ticket", None),
        ("I want a refund for order K7M2QX", "get_support_contacts"),
        ("how are you doing?", None),
        ("what is your policy on refunds?", None),
        ("how long do refunds take?", None),
    ],
)
async def test_our_people_are_customers_too(message, tool):
    for who in ("ops", "support", "finance"):
        agent = keyword_route(message, WHO[who]).agent
        first = await first_step(message, agent, tools=tools_of(who, agent))
        names = [c["name"] for c in first.tool_calls]
        assert names == [tool] if tool else not {t for _, t, _ in ASKED} & set(names), (who, agent, names)


@pytest.mark.parametrize(
    ("who", "message", "tool"),
    [
        ("support", "how is Jollof Junction doing?", None),
        ("support", "which riders are online?", None),
        ("finance", "which requests are waiting?", None),
        ("finance", "how often did the customer of order K7M2QX order?", None),
        ("finance", "where is the refund for order K7M2QX?", "list_pending_refunds"),  # which it may see
    ],
)
async def test_a_role_that_may_not_see_it_hears_so_without_a_model(who, message, tool):
    agent = keyword_route(message, WHO[who]).agent
    first = await first_step(message, agent, tools=tools_of(who, agent))
    if tool:
        assert [c["name"] for c in first.tool_calls] == [tool]
    else:
        assert not first.tool_calls and first.content.startswith("Your role doesn't show you that.")


@pytest.mark.parametrize(
    ("who", "agent", "said"),
    [
        ("owner", "restaurant", "Your orders, your menu and your figures are in the partner dashboard."),
        ("owner", "analytics", "Your orders, your menu and your figures are in the partner dashboard."),
        (
            "ops",
            "admin",
            "open alerts, refunds that wait, open requests, riders online, a customer (with the code",
        ),
        (
            "ops",
            "analytics",
            "You can ask me about how a shop is doing (with its name). The rest is in the Command",
        ),
        (
            "finance",
            "admin",
            "You can ask me about how the platform is doing, open alerts, refunds that wait. ",
        ),
        # The figures themselves need a model, so nobody is told to ask for them.
        ("finance", "analytics", "What our team works with is in the Command Centre."),
        ("marketing", "analytics", "What our team works with is in the Command Centre."),
        ("ops", "delivery", "You can ask me for food"),  # there they are a customer as well
        ("customer", "customer", "You can ask me for food"),
    ],
)
async def test_what_somebody_hears_when_nothing_was_understood(who, agent, said):
    """A kitchen and our own people are not told to look for food, and only of what their role may see."""
    heard = (await first_step("blah blah", agent, tools=tools_of(who, agent))).content
    assert said in heard
    if agent in ("restaurant", "admin", "analytics"):
        assert "food" not in heard
        assert "open_screen" not in AGENTS[agent].tools  # so the rules may not count on it
    assert "without that tool, say where it is" in " ".join(BASE_RULES.split())


@pytest.mark.parametrize("who", ["ops", "support", "finance"])
async def test_what_our_people_are_told_to_ask_is_understood(who):
    offered = {tool: words for tool, words in _TEAM_MAY_ASK.items() if tool in tools_of(who, "admin")}
    examples = {
        "get_customer_figures": "the customer of order K7M2QX",
        "get_shop_record": "how is Jollof Junction doing",
    }
    for tool, words in (offered | {t: w for t, w in examples.items() if t in offered}).items():
        agent = keyword_route(words, WHO[who]).agent
        first = await first_step(words, agent, tools=tools_of(who, agent))
        assert [c["name"] for c in first.tool_calls] == [tool], words


async def test_the_answers_for_our_people_without_a_model(offline_stack):
    stack = offline_stack
    assert (await chat(stack, "any alerts?", who="ops"))["reply"] == "There are no open alerts."
    assert "Nothing waits for us." in (await chat(stack, "overview", who="finance"))["reply"]

    undecided = await being_checked(stack)
    refunds = (await chat(stack, "which refunds are waiting?", who="finance"))["reply"].split("\n")
    assert refunds[0] == "Refunds to decide: 1. Need bank details: 0. Did not go through: 0. On their way: 0."
    assert refunds[1].startswith(f"• ₦3,000 for order {undecided['short_code']} waits for a decision: ")
    assert refunds[1].endswith(" by Sade)")
    pidgin = (await chat(stack, "abeg which refunds never get decision", who="finance"))["reply"]
    assert pidgin.startswith("Refunds wey we go decide: 1.")

    ticket = await sent(stack, "other", "Do you deliver to Epe?", who="customer2")
    asked = (await chat(stack, "open requests", who="support"))["reply"].split("\n")
    assert asked[0] == "Open requests: 1. Overdue: 0. Passed on: 0. With nobody yet: 1."
    assert asked[1].startswith(f"• {ticket['reference']}, Something else: open, with nobody, waits since ")
    await by_our_team(stack, ticket["id"], status="resolved", resolution="Soon")
    one = (await chat(stack, ticket["reference"], who="support"))["reply"]
    assert one.startswith(f"• {ticket['reference']}, Something else: resolved")
    none = (await chat(stack, "HELP-222222", who="support"))["reply"]
    assert none == "I couldn't find a request with that number."

    code = undecided["short_code"]
    figures = (await chat(stack, f"how often did the customer of order {code} order?", who="support"))[
        "reply"
    ]
    assert figures.startswith(
        f"The customer of order {code}. Orders: 1, completed: 1, called off by them: 0.\nThey are not blocked."
    )
    assert "waits for a decision" in figures and "Ada" not in figures
    unknown = (await chat(stack, "customer of order K7M2QX", who="support"))["reply"]
    assert unknown.startswith("Sorry, no customer has K7M2QX among their latest orders.")

    shop_record = (await chat(stack, "how is Jollof Junction doing?", who="ops"))["reply"].split("\n")
    assert shop_record[0] == f"{NAME} (Lekki Phase 1), last 30 days:"
    assert "• Score: None yet: that takes 10 orders" in shop_record
    assert any(line.startswith("• Orders: 1 received") for line in shop_record)
    riders = (await chat(stack, "which riders are online?", who="ops"))["reply"]
    assert riders.startswith("Riders online: ")
    overview = (await chat(stack, "how are we doing today?", who="ops"))["reply"]
    assert overview.startswith("Orders today: ") and "refunds to decide: 1" in overview


async def test_the_texts_for_our_people_in_both_languages():
    alerts = {
        "counts": {"normal": 0, "high": 1, "urgent": 2},
        "alerts": [
            {
                "title": "No rider found",
                "priority": "urgent",
                "minutes": 21,
                "text": "Nobody has taken order MX8DDT.",
            }
        ],
    }
    assert render("list_open_alerts", alerts, "en") == (
        "Open alerts: 2 urgent, 1 high.\n• No rider found (urgent, 21 min): Nobody has taken order MX8DDT."
    )
    assert render("list_open_alerts", alerts, "pcm").startswith("Alerts wey still open: 2 urgent, 1 high.")
    overview = {
        "orders_today": 12,
        "active_orders": 3,
        "riders_online": 5,
        "riders_busy": 2,
        "open_alerts": {"normal": 0, "high": 0, "urgent": 1},
        "open_tickets": 4,
        "overdue_tickets": 1,
        "pending_refunds": 0,
        "stopped_refunds": 2,
        "waiting_for_a_rider": [{"order_code": "MX8DDT", "shop": "Suya Lane", "since": "2:10 PM"}],
    }
    assert render("get_admin_overview", overview, "en") == (
        "Orders today: 12, going on now: 3. Riders online: 5, on a delivery: 2.\n"
        "Open alerts: 1 urgent.\n"
        "Waiting for us: requests: 4, overdue requests: 1, refunds that need bank details or did not go through: 2.\n"
        "Orders without a rider: MX8DDT from Suya Lane since 2:10 PM."
    )
    blocked = {
        "order_code": "K7M2QX",
        "orders": 9,
        "completed": 5,
        "called_off_by_the_customer": 4,
        "blocked": {"since": "2:10 PM", "why": "Never at the door"},
    }
    assert render("get_customer_figures", blocked, "en") == (
        "The customer of order K7M2QX. Orders: 9, completed: 5, called off by them: 4.\n"
        "They are blocked since 2:10 PM: Never at the door"
    )
    record = {
        "shop": "Suya Lane",
        "area": "Victoria Island",
        "days": 30,
        "score_out_of_100": 82,
        "orders": {"received": 44, "accepted": 40, "late": 3, "wrong": 0},
        "acceptance_rate": "91%",
        "late_rate": "8%",
        "why_orders_were_called_off": [{"text": "No light", "count": 2}],
        "complaints": {"missing item": 1},
        "rating": 4.8,
        "ratings": 2031,
        "orders_that_count_against_it": [
            {"order_code": "K7M2QX", "why": "It was late"},
            {"order_code": "MX8DDT", "why": "It was late", "left_out": True},
        ],
    }
    assert render("get_shop_record", record, "en") == (
        "Suya Lane (Victoria Island), last 30 days:\n"
        "• Score: 82 out of 100\n"
        "• Orders: 44 received, 40 accepted, 3 late\n"
        "• Rates: acceptance 91%, late 8%\n"
        "• Called off because: No light (2)\n"
        "• Complaints: 1 missing item\n"
        "• Rating: 4.8 from 2031\n"
        "• Counted against it: K7M2QX (It was late)"
    )


async def test_a_shop_that_can_not_be_found_or_read():
    class Api:
        async def get(self, path: str, **_: Any) -> Any:
            return []

    with pytest.raises(ToolError) as e:
        await get_shop_record(ShopRecordArgs(shop="?!"), SimpleNamespace(api=Api()))
    assert e.value.code == "not_found"


async def test_when_the_api_can_not_be_reached(stack, monkeypatch):
    """Nobody is told that nothing waits."""
    read, down = GudMealApi.get, "Yummy Chops service is temporarily unreachable"

    async def not_for_our_team(self, path: str, **params: Any) -> Any:
        if path.startswith("/v1/admin/"):
            raise ApiError(503, "api_unreachable", down)
        return await read(self, path, **params)

    monkeypatch.setattr(GudMealApi, "get", not_for_our_team)
    for tool, args in (
        ("list_pending_refunds", {}),
        ("list_open_tickets", {}),
        ("get_admin_overview", {}),
        ("get_shop_record", {"shop": NAME}),
    ):
        assert why_not(*await ask(stack, tool, args, who="ops", agent="admin")) == down, tool


async def test_an_order_the_team_reads_is_still_the_customers(stack):
    """The code of an order comes from the order itself, which our team may read; the answer never holds more of it."""
    order = await being_checked(stack)
    data = await told(stack, "list_pending_refunds", who="finance")
    seen = await get(stack, order["id"], "finance")
    assert data["refunds"][0]["order_code"] == seen["short_code"]
    nobody_named(data)
