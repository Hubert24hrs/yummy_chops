"""A question to a database that takes long is written to the log, without what somebody typed."""

from __future__ import annotations

import logging

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from gudmeal_api import logging_setup
from gudmeal_api.ledger.db import Database
from gudmeal_api.logging_setup import watch_time


def said(caplog) -> list[dict]:
    return [r.extra_fields for r in caplog.records if r.message == "slow query"]


async def ask(value: str) -> None:
    db = Database("sqlite+aiosqlite:///:memory:")
    try:
        async with db.session() as s:
            await s.execute(text("SELECT :phone\n   AS  phone"), {"phone": value})
    finally:
        await db.dispose()


async def test_a_slow_question_is_logged_without_its_values(caplog, monkeypatch):
    monkeypatch.setattr(logging_setup, "SLOW", 0.0)
    with caplog.at_level(logging.WARNING):
        await ask("+2348012345678")
    [slow] = [x for x in said(caplog) if "phone" in x["sql"]]
    assert slow["sql"] == "SELECT ? AS phone" and slow["ms"] >= 0
    assert "2348012345678" not in caplog.text


async def test_an_error_does_not_say_what_somebody_typed():
    """The server writes errors to its log."""
    db = Database("sqlite+aiosqlite:///:memory:")
    try:
        with pytest.raises(OperationalError) as failed:
            async with db.session() as s:
                await s.execute(text("INSERT INTO nowhere VALUES (:words)"), {"words": "Call 0803 123 4567"})
    finally:
        await db.dispose()
    assert "nowhere" in str(failed.value) and "0803" not in str(failed.value)


async def test_a_quick_one_is_not(caplog):
    with caplog.at_level(logging.WARNING):
        await ask("x")
        with watch_time(logging.getLogger("test"), collection="orders"):
            pass
    assert said(caplog) == []


def test_questions_to_the_documents(caplog, monkeypatch):
    monkeypatch.setattr(logging_setup, "SLOW", 0.0)
    with caplog.at_level(logging.WARNING), pytest.raises(ValueError):
        with watch_time(logging.getLogger("test"), collection="orders", where=["status in"]):
            raise ValueError("also when it fails")
    [slow] = said(caplog)
    assert (slow["collection"], slow["where"]) == ("orders", ["status in"])
