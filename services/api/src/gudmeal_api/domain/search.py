"""Finding dishes and shops from what somebody types, also half a word or one with a mistake in it."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from difflib import SequenceMatcher

STOPWORDS = {"and", "with", "the", "of", "in", "a", "an", "&", "for"}
#: Words kept with an item to find it by. Each one is an entry in the database's index.
KEPT = 60
#: Raise it when `search_keywords` changes: the nightly job then works out the words of every item again.
WORDS_VERSION = 2


def words_of(text: str | None) -> list[str]:
    """The words of a text, without accents and capitals: "Adébáyọ̀ O'Neil" is adebayo and oneil."""
    plain = unicodedata.normalize("NFKD", text or "").replace("'", "").replace("’", "")
    letters = "".join(ch for ch in plain if not unicodedata.combining(ch)).casefold()
    return re.findall(r"[^\W_]+", letters)


def _telling(text: str) -> list[str]:
    return [w for w in dict.fromkeys(words_of(text)) if w not in STOPWORDS and len(w) >= 2]


def _beginnings(words: Iterable[str]) -> list[str]:
    return [word[:n] for word in words for n in range(3, min(len(word), 8))]


def search_keywords(name: str, *more: str) -> list[str]:
    """What an item is found by: the words of its name and how they begin, then as many of the others as there is room for.
    A long description must not push out the name."""
    own, others = _telling(name), _telling(" ".join(t or "" for t in more))
    return list(dict.fromkeys([*own, *_beginnings(own), *others, *_beginnings(others)]))[:KEPT]


def query_tokens(query: str) -> list[str]:
    """What to look up for a search: every word as typed, then its beginnings down to half its length, so a word that
    is half typed or misspelt still finds something ("jolof") but "paracetamol" does not find "party"."""
    words = _telling(query)
    starts = [w[:n] for w in words for n in range(min(len(w) - 1, 7), max(3, (len(w) + 1) // 2) - 1, -1)]
    return list(dict.fromkeys([*words, *starts]))[:30]  # the most Firestore compares in one query


def _meant(word: str, typed: str) -> bool:
    """Whether somebody who typed this may have meant that word: its beginning, or a small mistake."""
    if word.startswith(typed):
        return True
    return len(typed) >= 4 and SequenceMatcher(None, word, typed).ratio() >= 0.8


def shop_matches(query: str, *texts: str) -> bool:
    """Whether every word that was typed is about this shop: its name, area, kind of food or tags."""
    asked = _telling(query)
    words = {w for text in texts for w in words_of(text)}
    return bool(asked) and all(any(_meant(word, typed) for word in words) for typed in asked)
