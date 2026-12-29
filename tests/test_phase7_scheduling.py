"""Phase 7 — the scheduling job: run schedule.txt and write response.txt.

Runs the build and scheduling jobs locally (see local_workflow.py). Adding
exercises makes live API Ninjas requests.
NOTE: like the other suites this deletes the local HW3 database volumes.
"""

import json
import re

import pytest

from conftest import ROOT, compose
from local_workflow import JobRunner, base_env, load, secrets

# Windows line endings, a blank line, odd spacing and no final newline on purpose
SCHEDULE = "\r\n".join([
    'exercise: Pushups;',
    'exercise: Barbell Curl;',
    'schedule: {"user-num": 2, "exercise-code": "pus1", "date": "27/11/2026", "period": "morning"};',
    '',
    'schedule: {"user-num": 1, "exercise-code": "bar1", "date": "27/11/2026"};',
    'schedule: {"user-num": 3, "exercise-code": "pus1", "date": "27/11/2026", "period": "morning"};',
    'schedule: {"user-num": 3, "exercise-code": "pus1", "date": "04/12/2026", "period": "morning"};',
    'exercise: Push Up;',
    'schedule:  {"user-num":3,"exercise-code":"pus1","date":"05/12/2026","period":"evening"} ;',
])


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    """Returns run(change) -> (job, response.txt text or None)."""
    root = tmp_path_factory.mktemp("phase7")
    build = JobRunner("build", root / "build", root / "artifacts", base_env(), secrets()).run()
    assert not build.failed, build.output[-3000:]
    count = iter(range(100))

    def _run(change=None):
        compose("down", "-v")               # a GitHub runner starts with no containers
        response = root / "artifacts/response.txt/response.txt"
        response.unlink(missing_ok=True)
        if response.parent.exists():
            response.parent.rmdir()
        try:
            job = JobRunner("scheduling", root / f"job{next(count)}", root / "artifacts",
                            base_env(), secrets(), change).run()
        finally:
            compose("down", "-v")
        return job, response.read_text() if response.exists() else None

    yield _run
    for f in root.rglob("images.tar.gz"):
        f.unlink()


@pytest.fixture(scope="module")
def result(run):
    job, text = run(lambda ws: (ws / "schedule.txt").write_bytes(SCHEDULE.encode()))
    assert not job.failed, job.output[-3000:]
    return job, text


@pytest.fixture(scope="module")
def lines(result):
    assert result[1].endswith("\n")
    return result[1].splitlines()


def output(line, prefix):
    assert line.startswith(prefix) and line.endswith(";"), line
    return json.loads(line[len(prefix):-1])


# --- response.txt, line by line --------------------------------------------

def test_user_ids_come_first(lines):
    # The database starts empty and user-ids count up from 1
    assert lines[:6] == [
        "Cust-1 user-id = 1;", "Cust-2 user-id = 2;", "Cust-3 user-id = 3;",
        "Trainer-1 user-id = 4;", "Trainer-2 user-id = 5;", "Trainer-3 user-id = 6;",
    ]


def test_entries_in_order_and_unchanged(lines):
    assert lines[6:14] == [
        "Executed exercise: Pushups and exercise-code = pus1;",
        "Executed exercise: Barbell Curl and exercise-code = bar1;",
        'Executed schedule: {"user-num": 2, "exercise-code": "pus1", "date": "27/11/2026", "period": "morning"};',
        'Executed schedule: {"user-num": 1, "exercise-code": "bar1", "date": "27/11/2026"};',
        'Executed schedule: {"user-num": 3, "exercise-code": "pus1", "date": "27/11/2026", "period": "morning"};',
        'Executed schedule: {"user-num": 3, "exercise-code": "pus1", "date": "04/12/2026", "period": "morning"};',
        # API Ninjas has no exercise called exactly "Push Up", so there is no code
        "Executed exercise: Push Up and exercise-code = None;",
        'Executed schedule:  {"user-num":3,"exercise-code":"pus1","date":"05/12/2026","period":"evening"};',
    ]


def test_get_exercises(lines):
    exercises = output(lines[14], "Executed GET /exercises output: ")
    assert [e["exercise-code"] for e in exercises] == ["pus1", "bar1"]
    assert set(exercises[0]) == {"name", "type", "muscle-group", "difficulty", "exercise-code"}


def test_get_schedule_has_only_accepted_bookings(lines):
    # Rejected: the slot taken by user 2, and 04/12 when no trainer is available
    schedule = output(lines[15], "Executed GET /schedule output: ")
    got = {(a["user-id"], a["exercise-code"], a["date"]) for a in schedule}
    assert len(schedule) == 3
    assert got == {(2, "pus1", "27/11/2026"), (1, "bar1", "27/11/2026"), (3, "pus1", "05/12/2026")}
    assert next(a for a in schedule if a["user-id"] == 2)["period"] == "morning"


def test_get_trainer_appointments(lines):
    assert len(lines) == 19
    dates = [output(lines[16 + i], f"Executed GET /trainers/{4 + i}/appts: ") for i in range(3)]
    assert sorted(d for ds in dates for d in ds) == ["05/12/2026", "27/11/2026", "27/11/2026"]
    # Only trainer-3 is available on 05/12
    assert "05/12/2026" in dates[2]


def test_api_key_is_not_printed(result):
    clean = secrets()["API_NINJAS_KEY"] not in result[0].output + result[1]
    assert clean, "API key found in the output"


# --- other runs ------------------------------------------------------------

def test_repo_schedule_file(run):
    text = (ROOT / "schedule.txt").read_text()
    entries = [l for l in text.splitlines() if l.strip()]
    assert any(l.startswith("schedule:") and '"period"' not in l for l in entries)
    job, response = run()
    assert not job.failed, job.output[-3000:]
    assert len(re.findall(r"^Executed (?:exercise|schedule):", response, re.M)) == len(entries)
    schedule = re.search(r"^Executed GET /schedule output: (.*);$", response, re.M).group(1)
    bookings = sum(l.startswith("schedule:") for l in entries)
    assert 0 < len(json.loads(schedule)) < bookings, "one booking should be rejected"


def test_missing_schedule_file_fails_but_uploads_what_exists(run):
    job, response = run(lambda ws: (ws / "schedule.txt").unlink())
    assert job.failed
    assert len(response.splitlines()) == 6


def test_job_only_runs_after_the_test_job():
    assert load()["jobs"]["scheduling"]["needs"] == "test"
    assert "if" not in load()["jobs"]["scheduling"]
