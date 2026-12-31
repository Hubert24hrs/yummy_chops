"""docs/ENVIRONMENT.md names every setting of the platform, with the default the code has: whoever sets up a server finds
nothing missing, and nothing that is long gone."""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from gudmeal_api.config import Settings

ROOT = Path(__file__).parents[4]
PAGE = (ROOT / "docs/ENVIRONMENT.md").read_text(encoding="utf-8")


def _section(number: int) -> str:
    return re.search(rf"^## {number}\. .*?(?=^## |\Z)", PAGE, re.M | re.S).group(0)  # type: ignore[union-attr]


def _rows(number: int) -> dict[str, list[str]]:
    """Setting → what stands in the other columns."""
    rows: dict[str, list[str]] = {}
    for line in _section(number).splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
        if line.startswith("| `") and len(cells) > 1:
            for name in re.findall(r"`([A-Z][A-Z0-9_]+)`", cells[0]):
                assert name not in rows, f"{name} is there twice"
                rows[name] = cells[1:]
    return rows


def _as_written(default: Any) -> str | None:
    """A default as the page writes it; None when it is described in words there."""
    if default is None or default == "" or default == []:
        return "none"
    if isinstance(default, bool):
        return f"`{str(default).lower()}`"
    if isinstance(default, int | float):
        return f"`{default:g}`" if isinstance(default, float) else f"`{default}`"
    return f"`{default}`" if isinstance(default, str) else None


def _yummys_settings() -> dict[str, tuple[bool, Any]]:
    """Setting → (whether it is a secret, its default). Read from the text: Yummy is a service of its own."""
    tree = ast.parse((ROOT / "services/agents/src/gudmeal_agents/config.py").read_text(encoding="utf-8"))
    settings = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Settings")
    found: dict[str, tuple[bool, Any]] = {}
    for line in settings.body:
        if isinstance(line, ast.AnnAssign) and isinstance(line.target, ast.Name):
            value = line.value
            if isinstance(value, ast.Call):  # Field(default=…), SecretStr(…)
                value = next((k.value for k in value.keywords if k.arg == "default"), None)
            default = ast.literal_eval(value) if value is not None else [...]
            found[line.target.id.upper()] = ("SecretStr" in ast.unparse(line.annotation), default)
    return found


def _apis_settings() -> dict[str, tuple[bool, Any]]:
    found: dict[str, tuple[bool, Any]] = {}
    for name, field in Settings.model_fields.items():
        default = field.get_default(call_default_factory=True)
        secret = isinstance(default, SecretStr) or "SecretStr" in str(field.annotation)
        found[name.upper()] = (secret, [...] if isinstance(default, SecretStr) else default)
    return found


#: Addresses of a database: they hold its password online.
ALSO_SECRET = {"DATABASE_URL"}


@pytest.mark.parametrize(("number", "settings"), [(1, _apis_settings()), (2, _yummys_settings())])
def test_every_setting_of_both_services_is_there(number: int, settings: dict[str, tuple[bool, Any]]) -> None:
    rows = _rows(number)
    assert sorted(settings.keys() - rows.keys()) == [], "missing on the page"
    assert sorted(rows.keys() - settings.keys()) == [], "on the page, but not in the code"
    for name, (secret, default) in settings.items():
        what, written, _online = rows[name]
        assert ("**Secret.**" in what) == (secret or name in ALSO_SECRET), f"{name}: secret or not?"
        if (expected := _as_written(default)) is not None:
            assert written == expected, name
        else:
            assert written, name


def _names(pattern: str, *folders: str) -> set[str]:
    found: set[str] = set()
    for folder in folders:
        for file in ROOT.glob(folder):
            if "node_modules" not in file.parts and ".next" not in file.parts:
                found |= set(re.findall(pattern, file.read_text(encoding="utf-8")))
    return found


def test_every_setting_of_the_websites_is_there() -> None:
    used = _names(
        r"process\.env\.([A-Z][A-Z0-9_]+)",
        *(f"apps/*/{where}" for where in ("src/**/*.ts", "src/**/*.tsx", "next.config.ts")),
        "packages/*/src/**/*.ts",
        "packages/*/src/**/*.tsx",
    ) - {"NODE_ENV"}
    assert "NEXT_PUBLIC_API_URL" in used
    assert sorted(used - _rows(3).keys()) == []
    examples = _names(r"(?m)^#? ?([A-Z][A-Z0-9_]+)=", "apps/*/.env.example")
    assert "NEXT_PUBLIC_FIREBASE_APP_ID" in examples
    assert sorted(examples - _rows(3).keys()) == []


def test_every_setting_of_the_apps_is_there() -> None:
    used = _names(r"fromEnvironment\(\s*'([A-Z][A-Z0-9_]+)'", "mobile/*/lib/**/*.dart")
    assert "API_URL" in used
    assert sorted(used - _rows(4).keys()) == []


def test_the_examples_name_only_what_exists() -> None:
    known = _rows(1).keys() | {"FIREBASE_AUTH_EMULATOR_HOST", "FIRESTORE_EMULATOR_HOST"}
    found = _names(r"(?m)^#? ?([A-Z][A-Z0-9_]+)=", "services/api/.env.example")
    assert sorted(found - known) == []
    known = _rows(2).keys() | {
        "FIREBASE_AUTH_EMULATOR_HOST",
        "LANGSMITH_TRACING",
        "LANGSMITH_API_KEY",
        "LANGSMITH_PROJECT",
    }
    found = _names(r"(?m)^#? ?([A-Z][A-Z0-9_]+)=", "services/agents/.env.example")
    assert sorted(found - known) == []


def test_nothing_secret_is_written_there() -> None:
    assert not re.search(r"sk_(live|test)_[A-Za-z0-9]{8,}|AIza[0-9A-Za-z_-]{10,}|-----BEGIN", PAGE)
