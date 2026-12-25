"""How dishes and shops are found (domain/search.py), and what a typed answer on WhatsApp means."""

from __future__ import annotations

import pytest

from gudmeal_api.domain.search import KEPT, query_tokens, search_keywords, shop_matches
from gudmeal_api.domain.whatsapp import yes_or_no


def test_a_long_description_does_not_push_out_the_name():
    long = " ".join(f"alpha{chr(97 + n // 26)}{chr(97 + n % 26)}word" for n in range(80))
    words = search_keywords("Yam and egg sauce", long, "breakfast local", "Nigerian")
    assert {"yam", "egg", "sauce", "sau", "sauc"} <= set(words)
    assert len(words) == KEPT and "and" not in words


def test_accents_make_no_difference():
    assert "ofada" in search_keywords("Ọ̀fàdá rice")
    assert query_tokens("ọ̀fàdá") == ["ofada", "ofad", "ofa"]


@pytest.mark.parametrize(
    ("typed", "found"),
    [
        ("jollof", True),
        ("jolof", True),
        ("Junction jollof", True),
        ("jollof lekki", True),
        ("jol", True),
        ("nigerian", True),
        ("jollof ikeja", False),
        ("party", False),
        ("the", False),
    ],
)
def test_a_shop_by_the_words_that_were_typed(typed, found):
    assert shop_matches(typed, "Jollof Junction", "Lekki Phase 1", "Nigerian", "rice") is found


def test_a_near_word_is_not_the_same_word():
    assert not shop_matches("rice", "Rich Foods")
    assert shop_matches("shwarma", "Shawarma Republic")


@pytest.mark.parametrize(
    ("text", "question", "answer"),
    [
        ("Yes please", "Order from Jollof Junction?", True),
        ("no", "Cancel order K7M2QX?", False),
        ("yes", "Cancel order K7M2QX?", True),
        ("cancel", "Order from Jollof Junction?", False),
        ("Cancel please", "Cancel order K7M2QX?", None),  # it could mean either: ask again
        ("How long will it take?", "Order from Jollof Junction?", None),
    ],
)
def test_yes_or_no_on_whatsapp(text, question, answer):
    assert yes_or_no(text, question) is answer
