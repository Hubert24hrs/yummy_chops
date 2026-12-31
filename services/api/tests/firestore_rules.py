"""What Firestore refuses and the in-memory store does not notice, so that what would fail online fails its test.

The biggest of these are indexes. Firestore answers a query only from an index: it makes one for every single field by itself, and
joins those for filters with `==`; whatever sorts or compares one field while it filters on another needs an index of its own in
`firebase/firestore.indexes.json`. Even its emulator does not check that."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from gudmeal_api.repositories.store import Filter, OrderBy

FILE = Path(__file__).parents[3] / "firebase/firestore.indexes.json"
SAME = {"==", "in", "array_contains", "array_contains_any"}
UP, DOWN = "ASCENDING", "DESCENDING"
MOST = 30  # alternatives in one query


def _read() -> tuple[dict[str, list[list[tuple[str, str]]]], set[tuple[str, str]]]:
    spec = json.loads(FILE.read_text(encoding="utf-8"))
    made: dict[str, list[list[tuple[str, str]]]] = {}
    for index in spec["indexes"]:
        fields = [(f["fieldPath"], f.get("order") or f["arrayConfig"]) for f in index["fields"]]
        made.setdefault(index["collectionGroup"], []).append(fields)
    without = {
        (f["collectionGroup"], f["fieldPath"]) for f in spec.get("fieldOverrides", []) if not f.get("indexes")
    }
    return made, without


INDEXES, NOT_INDEXED = _read()


def problem(collection: str, where: Iterable[Filter], order_by: Iterable[OrderBy]) -> str | None:
    """Why Firestore would refuse this query, or None."""
    name = collection.strip("/").rsplit("/", 1)[-1]
    filters = list(where)
    same = {field for field, op, _ in filters if op in SAME}
    compared = [field for field, op, _ in filters if op not in SAME]
    alternatives = 1
    for field, op, value in filters:
        if op in ("in", "not-in", "array_contains_any"):
            if not value:
                return f"{name}: {field} {op} with an empty list"
            alternatives *= len(value)
        if op in ("<", "<=", ">", ">=") and value is None:
            return f"{name}: {field} {op} nothing"
    if alternatives > MOST:
        return f"{name}: {alternatives} alternatives, {MOST} at most"
    if sum(op.startswith("array_contains") for _, op, _ in filters) > 1:
        return f"{name}: two filters on lists"
    # What the answer is sorted by: as asked, and by the fields that are compared.
    sort = [(field, DOWN if way == "desc" else UP) for field, way in order_by if field not in same]
    sort += [
        (field, sort[-1][1] if sort else UP) for field in dict.fromkeys(compared) if field not in dict(sort)
    ]
    for field in {*same, *dict(sort)}:
        if (name, field) in NOT_INDEXED or any(
            (name, field.rsplit(".", n)[0]) in NOT_INDEXED for n in range(1, 4)
        ):
            return f"{name}: {field} has no index at all"
    if not sort or (not same and len(sort) == 1):
        return None
    # An index fits when it ends with that order and starts with filtered fields; several that fit are joined.
    covered: set[str] = set()
    for index in INDEXES.get(name, []):
        head, tail = index[: -len(sort)], index[-len(sort) :]
        if tail == sort and {field for field, _ in head} <= same:
            if not same:
                return None
            covered |= {field for field, _ in head}
    if same and covered >= same:
        return None
    missing = sorted(same - covered)
    return f"{name}: no index for {' + '.join(missing) or 'the order'} with {sort}"


def bad_write(kind: str, path: str, data: dict[str, Any] | None) -> str | None:
    """Why Firestore would refuse to write this, or None."""
    if kind == "delete":
        return None
    if not data:
        return f"{path}: an update with nothing in it" if kind == "update" else None
    if kind == "update":
        for key in data:
            if re.search(r"[~*/\[\]]", key) or "" in key.split("."):
                return f"{path}: {key!r} is no path to a field"
    if why := _bad_value(data):
        return f"{path}: {why}"
    if len(json.dumps(data, default=str)) > 1_000_000:
        return f"{path}: larger than a document may be"
    return None


def _bad_value(value: Any, inside_list: bool = False) -> str | None:
    if isinstance(value, dict):
        if any(not isinstance(key, str) or not key for key in value):
            return "a key that is no text"
        return next((why for v in value.values() if (why := _bad_value(v))), None)
    if isinstance(value, list):
        if inside_list:
            return "a list directly in a list"
        return next((why for v in value if (why := _bad_value(v, inside_list=True))), None)
    if value is None or isinstance(value, (bool, int, float, str, bytes, datetime)):
        return None
    return f"a {type(value).__name__} can't be kept"
