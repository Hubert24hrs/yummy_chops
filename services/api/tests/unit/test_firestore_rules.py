"""The rules in tests/firestore_rules.py themselves: they are only worth something if they notice."""

import pytest

from firestore_rules import bad_write, problem

NEWEST = [("created_at", "desc")]


@pytest.mark.parametrize(
    ("collection", "where", "order_by"),
    [
        ("orders", [("customer_id", "==", "u")], NEWEST),
        (
            "orders",
            [("customer_id", "==", "u"), ("status", "in", ["draft", "completed"])],
            [],
        ),  # joined by itself
        ("orders", [("rider_id", "==", "u"), ("status", "in", ["draft", "completed"])], NEWEST),
        ("orders", [], NEWEST),
        ("orders", [("created_at", ">", 1)], []),
        ("orders", [("created_at", ">", 1)], NEWEST),
        # Two indexes with the same order are joined.
        ("support_tickets", [("category", "==", "other"), ("restaurant_id", "==", "r")], NEWEST),
    ],
)
def test_what_firestore_answers(collection, where, order_by):
    assert problem(collection, where, order_by) is None


@pytest.mark.parametrize(
    ("collection", "where", "order_by", "why"),
    [
        ("orders", [("short_code", "==", "X")], NEWEST, "no index for short_code"),
        ("orders", [("customer_id", "==", "u")], [("created_at", "asc")], "no index for customer_id"),
        ("orders", [("customer_id", "==", "u"), ("total", ">", 1)], [], "no index for customer_id"),
        ("orders", [("status", "in", [])], [], "empty list"),
        ("orders", [("status", "in", list(range(31)))], [], "31 alternatives"),
        ("orders", [("accepted_at", "<", None)], [], "nothing"),
        ("orders", [("breakdown.total_kobo", ">", 1)], [], "no index at all"),
    ],
)
def test_what_firestore_refuses(collection, where, order_by, why):
    assert why in (problem(collection, where, order_by) or "")


@pytest.mark.parametrize(
    ("kind", "data", "why"),
    [
        ("update", {}, "nothing in it"),
        ("update", {"facts.a/b": 1}, "no path to a field"),
        ("set", {"pins": [[6.4, 3.4]]}, "a list directly in a list"),
        ("set", {"notes": "x" * 1_000_001}, "larger than"),
        ("set", {"kinds": {"a"}}, "a set can't be kept"),
    ],
)
def test_what_can_not_be_written(kind, data, why):
    assert why in (bad_write(kind, "orders/x", data) or "")


def test_what_can_be_written():
    assert bad_write("update", "orders/x", {"rider.name": "Musa", "lines": [{"tags": ["a"]}]}) is None
    assert bad_write("set", "orders/x", {}) is None and bad_write("delete", "orders/x", None) is None
