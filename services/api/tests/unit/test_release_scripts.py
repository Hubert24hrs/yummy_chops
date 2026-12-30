"""What sets the server to work once it is online (infra/scripts/jobs.sh): a job that nobody starts does nothing. And what
tells our team when it needs them (alarms.sh): an alarm that listens for words nobody writes stays silent."""

import re
from pathlib import Path

from gudmeal_api.api.v1.system import internal

SCRIPTS = Path(__file__).parents[4] / "infra" / "scripts"
SERVER = Path(__file__).parents[2] / "src" / "gudmeal_api"
JOBS = "/internal/jobs/"
#: The online test server has two more, for its invented shops (docs/DEPLOYMENT.md §8).
ONLY_FOR_TESTERS = {"demo-shops", "seed-demo"}


def test_every_job_of_the_server_is_started():
    jobs = (SCRIPTS / "jobs.sh").read_text(encoding="utf-8")
    started = set(re.findall(r'^ +"([a-z-]+)\|', jobs, re.MULTILINE))
    ours = {str(r.path).removeprefix(JOBS) for r in internal.routes if str(r.path).startswith(JOBS)}
    assert ours == started | ONLY_FOR_TESTERS


def test_the_alarms_listen_for_what_the_server_writes():
    alarms = (SCRIPTS / "alarms.sh").read_text(encoding="utf-8")
    listens_for = set(re.findall(r'jsonPayload\.message=\\"([a-z ]+)\\"', alarms))
    assert listens_for == {"order alert", "rider emergency", "job step failed"}
    code = "".join(p.read_text(encoding="utf-8") for p in SERVER.rglob("*.py"))
    for words in listens_for:
        assert re.search(rf'(log_event\(logger, |logger\.exception\()"{words}"', code), words
    dead = re.search(r'subscription_id=\\"([a-z-]+)', alarms)
    assert dead and dead[1] in (SCRIPTS / "jobs.sh").read_text(encoding="utf-8")
