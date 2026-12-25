"""The rules for tickets (domain/support.py): when an answer is due, what can still be done, and what is hidden."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from gudmeal_api.domain.models import REQUESTS, SupportTicket, TicketMessage
from gudmeal_api.domain.operations import SupportTargets
from gudmeal_api.domain.refunds import FROM_CATEGORY
from gudmeal_api.domain.support import (
    ABOUT_THE_SHOP,
    IN_WORDS,
    answer_due,
    by_urgency,
    can_do,
    figures,
    is_overdue,
    more_urgent,
    own_view,
    reference_of,
    solve_due,
    waiting_since,
    without_contacts,
)

NOW = datetime(2026, 12, 25, 15, 0, tzinfo=UTC)
TARGETS = SupportTargets()


def ticket(**fields) -> SupportTicket:
    at = fields.pop("created_at", NOW)
    return SupportTicket(
        **{
            "id": "0f3a9c" + "0" * 26,
            "opened_by": "cust-1",
            "category": "other",
            "description": "Hello there",
            "waits_since": at,
            "created_at": at,
            "updated_at": at,
            **fields,
        }
    )


def test_the_clock_runs_while_they_wait_for_us():
    asked = ticket()
    assert answer_due(asked, TARGETS) == NOW + timedelta(days=1)
    assert solve_due(asked, TARGETS) == NOW + timedelta(hours=72)
    answered = ticket(waits_since=None, first_answer_at=NOW)
    assert answer_due(answered, TARGETS) is None and not is_overdue(
        answered, TARGETS, NOW + timedelta(hours=71)
    )
    assert is_overdue(answered, TARGETS, NOW + timedelta(hours=73)), "answered, but not solved"
    ended = ticket(status="resolved")
    assert solve_due(ended, TARGETS) is None and not is_overdue(ended, TARGETS, NOW + timedelta(days=99))
    # Opened again: the time to solve it starts afresh.
    again = ticket(reopened_at=NOW + timedelta(days=5), reopened=1)
    assert solve_due(again, TARGETS) == NOW + timedelta(days=8)


def test_a_ticket_from_before_all_this_still_reads_well():
    old = ticket(waits_since=None, resolution="We called the shop", status="in_progress")
    assert waiting_since(old) is None, "somebody answered"
    view = own_view(old, TARGETS, NOW)
    assert view["reference"] == "HELP-0F3A9C" == reference_of(old)
    assert view["messages"] == [{"at": NOW, "from": "team", "text": "We called the shop"}]
    assert view["can"]["escalate"], "an answer that does not help can be passed on"
    assert waiting_since(ticket(waits_since=None)) == NOW, "nobody answered"
    # Once they write again, the old answer stays where it was.
    more = ticket(
        resolution="We called the shop",
        messages=[TicketMessage(at=NOW + timedelta(hours=1), sender="customer", text="And?")],
    )
    assert [m["text"] for m in own_view(more, TARGETS, NOW)["messages"]] == ["We called the shop", "And?"]


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("Call 08031234567", "Call (number hidden)"),
        ("+234 803 123 4567 is mine", "(number hidden) is mine"),
        ("0803-123-4567.", "(number hidden)."),
        ("write to ada.obi+food@example.co.uk now", "write to (email hidden) now"),
        ("2 of 3 were missing, I paid 12,500", "2 of 3 were missing, I paid 12,500"),
        ("Order 7K2M9Q came at 14:35", "Order 7K2M9Q came at 14:35"),
    ],
)
def test_contacts_are_hidden_from_shops(text, shown):
    assert without_contacts(text) == shown


def test_what_can_be_done_ends():
    solved = ticket(status="resolved", resolved_at=NOW, resolution="Done")
    assert can_do(solved, TARGETS, NOW + timedelta(days=6))["reopen"]
    assert not can_do(solved, TARGETS, NOW + timedelta(days=8))["reopen"]
    assert not can_do(solved.model_copy(update={"reopened": 3}), TARGETS, NOW)["reopen"]
    assert can_do(solved, TARGETS, NOW + timedelta(days=30))["rate"]
    emergency = ticket(status="escalated", escalated_at=NOW, priority="urgent")
    assert not can_do(emergency, TARGETS, NOW + timedelta(days=1))["escalate"]


def test_the_most_urgent_comes_first():
    usual = ticket(id="usual", created_at=NOW - timedelta(hours=20))
    late = ticket(id="late", created_at=NOW - timedelta(hours=30))
    pressing = ticket(id="pressing", priority="high")
    trouble = ticket(id="trouble", priority="high", emergency=True)
    ordered = by_urgency([usual, pressing, late, trouble], TARGETS)
    assert [t.id for t in ordered] == ["trouble", "pressing", "late", "usual"]
    assert more_urgent("low") == "normal" and more_urgent("urgent") == "urgent"


def test_figures_without_any_ticket():
    empty = figures([], TARGETS, NOW)
    assert empty["opened"] == 0 and empty["on_time_percent"] is None and empty["by_person"] == []
    assert figures([ticket(category="operations")], TARGETS, NOW)["opened"] == 0, "alerts are not requests"


def test_every_kind_has_its_words():
    assert set(IN_WORDS) == set(REQUESTS) | {"operations"}
    assert set(FROM_CATEGORY) <= set(REQUESTS) and set(REQUESTS) >= ABOUT_THE_SHOP


def test_what_is_more_urgent_never_has_more_time():
    assert SupportTargets(first_answer_minutes={"urgent": 5}).first_answer_minutes["high"] == 120
    for wrong in ({"urgent": 200}, {"low": 10}, {"normal": 0}):
        with pytest.raises(ValidationError):
            SupportTargets(first_answer_minutes=wrong)
