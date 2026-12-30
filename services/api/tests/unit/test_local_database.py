"""The local stack makes its money tables once, in a file that stays (scripts/dev.mjs): with new columns it needs a new file.
Otherwise the server finds the old tables there, and every refund and payment ends in an error."""

import hashlib
import re
from pathlib import Path

from gudmeal_api.ledger.tables import Base

#: The version in the file's name, and a fingerprint of the columns that it was made for.
MADE_FOR = ("v7", "c39fad95daae")


def test_new_columns_get_a_new_practice_database():
    launcher = (Path(__file__).parents[4] / "scripts" / "dev.mjs").read_text(encoding="utf-8")
    version = re.search(r"gudmeal_local_.*?(v\d+)\.db", launcher)
    columns = sorted(f"{t.name}.{c.name}" for t in Base.metadata.tables.values() for c in t.columns)
    now = hashlib.sha256("\n".join(columns).encode()).hexdigest()[:12]
    assert version and (version[1], now) == MADE_FOR, (
        "raise the version in scripts/dev.mjs, then write both here"
    )
