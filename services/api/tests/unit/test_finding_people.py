"""Finding people by what they say on the phone (domain/people.py)."""

from __future__ import annotations

import pytest

from gudmeal_api.domain.people import (
    name_matches,
    order_code,
    phone_forms,
    search_names,
    waybill_code,
    words_of,
)


def test_names_are_found_without_accents_and_capitals():
    assert words_of("Adébáyọ̀ O'Neil-Okafor") == ["adebayo", "oneil", "okafor"]
    kept = search_names("Ada Okafor")
    assert kept == ["ad", "ada", "ok", "oka", "okaf", "okafo", "okafor"]
    assert search_names(None) == [] and search_names("  ") == []
    assert max(map(len, search_names("Oluwatobilobaoluwa"))) == 12


@pytest.mark.parametrize(
    ("asked", "found"),
    [("ada", True), ("oka", True), ("okafor ada", True), ("ada x", False), ("kafor", False), ("", False)],
)
def test_every_word_must_begin_a_word_of_the_name(asked, found):
    assert name_matches("Adaeze Okafor", words_of(asked)) is found


@pytest.mark.parametrize(
    "typed", ["08031234567", "0803 123 4567", "+234 803 123 4567", "2348031234567", "+2340803-123-4567"]
)
def test_a_nigerian_number_is_found_however_it_is_written(typed):
    assert {"+2348031234567", "08031234567"} <= set(phone_forms(typed))


def test_other_numbers_and_things_that_are_none():
    assert "+447700900123" in phone_forms("+44 7700 900123")
    for text in ("K7M2QX", "12", "Ada 2", "1234567890123456"):
        assert phone_forms(text) == []


def test_codes():
    assert order_code("#k7m2qx") == order_code("K7M 2QX") == "K7M2QX"
    for text in ("K7M2Q", "K7M2Q0", "ADAEZEE", "HELP-K7M2QX"):
        assert order_code(text) is None
    assert waybill_code("ycw 2345abcd") == "YCW2345ABCD"
    assert waybill_code("YC-2345") is None
