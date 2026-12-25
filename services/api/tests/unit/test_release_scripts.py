"""What sets the server to work once it is online (infra/scripts/jobs.sh): a job that nobody starts does nothing."""

import re
from pathlib import Path

from gudmeal_api.api.v1.system import internal

SCRIPT = Path(__file__).parents[4] / "infra" / "scripts" / "jobs.sh"
JOBS = "/internal/jobs/"
#: The online test server has two more, for its invented shops (docs/DEPLOYMENT.md §8).
ONLY_FOR_TESTERS = {"demo-shops", "seed-demo"}


def test_every_job_of_the_server_is_started():
    started = set(re.findall(r'^ +"([a-z-]+)\|', SCRIPT.read_text(encoding="utf-8"), re.MULTILINE))
    ours = {str(r.path).removeprefix(JOBS) for r in internal.routes if str(r.path).startswith(JOBS)}
    assert ours == started | ONLY_FOR_TESTERS
