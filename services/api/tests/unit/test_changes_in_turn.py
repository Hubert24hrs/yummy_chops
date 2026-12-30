"""Several people change the same documents at the same moment: Firestore lets one go first, the others start anew."""

from __future__ import annotations

import pytest
from google.api_core import exceptions as gexc

from gudmeal_api.errors import Conflict
from gudmeal_api.repositories import firestore_store as adapter


@pytest.fixture
def pauses(monkeypatch) -> list[float]:
    waited: list[float] = []

    async def note(seconds: float) -> None:
        waited.append(seconds)

    monkeypatch.setattr(adapter.asyncio, "sleep", note)
    return waited


def refused_while_reading() -> None:
    raise gexc.Aborted("Too much contention on these documents. Please try again.")


def refused_while_saving() -> None:
    """As Google's library says it."""
    raise ValueError("Failed to commit transaction in 1 attempts.") from gexc.Aborted("contention")


def refused_and_not_even_called_off() -> None:
    try:
        refused_while_saving()
    except ValueError:
        raise gexc.InvalidArgument("The referenced transaction has expired")  # noqa: B904 (so the library does it)


@pytest.mark.parametrize(
    "refuse", [refused_while_reading, refused_while_saving, refused_and_not_even_called_off]
)
async def test_whoever_was_refused_starts_anew(refuse, pauses):
    tries = []

    async def change() -> str:
        tries.append(1)
        if len(tries) < 4:
            refuse()
        return "saved"

    assert await adapter._in_turn(change) == "saved"
    assert len(tries) == 4 and len(pauses) == 3
    for waited, about in zip(pauses, adapter.PAUSES, strict=False):
        assert about * 0.5 <= waited <= about * 1.5


async def test_not_for_ever_and_the_reason_stays(pauses):
    tries = []

    async def change() -> None:
        tries.append(1)
        refused_while_saving()

    with pytest.raises(ValueError, match="Failed to commit"):
        await adapter._in_turn(change)
    assert len(tries) == len(adapter.PAUSES) + 1
    assert sum(adapter.PAUSES) < 10  # the phones wait for an answer all that time


@pytest.mark.parametrize(
    "refusal", [Conflict("Somebody else took it"), gexc.NotFound("no such document"), ValueError("a mistake")]
)
async def test_a_refusal_that_has_another_reason_is_not_repeated(refusal, pauses):
    tries = []

    async def change() -> None:
        tries.append(1)
        raise refusal

    with pytest.raises(type(refusal)):
        await adapter._in_turn(change)
    assert len(tries) == 1 and pauses == []
