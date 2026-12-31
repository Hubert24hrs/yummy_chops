"""docs/UPGRADE_CHECKLIST.md names the test and the journey of each situation that must be tested: they have to exist."""

import re
from pathlib import Path

ROOT = Path(__file__).parents[4]
TABLE = (ROOT / "docs/UPGRADE_CHECKLIST.md").read_text(encoding="utf-8")


def test_every_situation_has_a_test_that_exists():
    rows = re.findall(r"^\| (\d+) \|.*$", TABLE, re.M)
    assert [int(n) for n in rows] == list(range(1, 20))
    named = re.findall(r"`(test_\w+\.py)::(test_\w+)`", TABLE)
    assert len(named) >= 19
    for file, name in named:
        source = (ROOT / "services/api/tests/integration" / file).read_text(encoding="utf-8")
        assert re.search(rf"^async def {name}\(", source, re.M), f"{file} has no {name}"


def test_every_journey_exists():
    source = (ROOT / "services/api/scripts/e2e_local.py").read_text(encoding="utf-8")
    journeys = set(re.findall(r"^@flow\ndef (\w+)\(", source, re.M))
    for row in re.findall(r"^\| \d+ \|.*$", TABLE, re.M):
        column = row.split(" | ")[3]
        for name in re.findall(r"`(\w+)`", column):
            assert name in journeys, name
