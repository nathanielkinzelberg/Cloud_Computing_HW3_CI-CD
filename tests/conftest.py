"""Shared fixtures / helpers for the local HW3 phase suites.

`stack` starts the docker compose app from a clean slate. NOTE: it runs
`docker compose down -v`, which deletes the local HW3 database volumes.
Nothing here is autouse, so assn3_tests.py is unaffected in the workflow.
"""

import shlex
import shutil
import subprocess
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent

REGISTER_URL = "http://localhost:5001"
TRAINER_URL = "http://localhost:5002"
SCHEDULE_URL = "http://localhost:5003"

ADMIN_ID = 0
ADMIN_KEY = "ytngh52@gb&&ubt8"
ADMIN_H = {"X-Api-Key": ADMIN_KEY}

# Booking window: 15 Nov 2026 .. 15 Dec 2026 inclusive
WINDOW = [(date(2026, 11, 15) + timedelta(d)).strftime("%d/%m/%Y") for d in range(31)]
_dates = iter(WINDOW)


def docker(*args, timeout=600):
    """Run a docker command; go through `sg docker` if the shell lacks the group."""
    cmd = ["docker", *args]
    direct = subprocess.run(["docker", "info"], capture_output=True).returncode == 0
    if not direct and shutil.which("sg"):
        cmd = ["sg", "docker", "-c", shlex.join(cmd)]
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)


def compose(*args, timeout=600):
    return docker("compose", *args, timeout=timeout)


def _wait_ready(timeout=90):
    """Wait until every service answers HTTP (any status code counts)."""
    deadline = time.time() + timeout
    waiting = {REGISTER_URL, TRAINER_URL, SCHEDULE_URL}
    while waiting and time.time() < deadline:
        for url in list(waiting):
            try:
                requests.get(url, timeout=3)
                waiting.discard(url)
            except requests.RequestException:
                pass
        time.sleep(1)
    if waiting:
        logs = compose("logs", "--tail", "30").stdout
        raise RuntimeError(f"not answering: {sorted(waiting)}\n{logs}")


@pytest.fixture(scope="session")
def stack():
    compose("down", "-v")
    up = compose("up", "-d", "--build")
    assert up.returncode == 0, f"compose up failed:\n{up.stderr}"
    _wait_ready()
    yield
    compose("down")


def hdr(user):
    """Only X-Api-Key: the assignment defines no other auth header."""
    return {"X-Api-Key": user["API-key"]}


def rand_name(prefix="u"):
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def register(role="cust", name=None):
    r = requests.post(f"{REGISTER_URL}/register",
                      json={"name": name or rand_name(role), "role": role})
    assert r.status_code == 201, r.text
    return r.json()


def take_date():
    """A booking date no other test uses."""
    return next(_dates)


def trainer_on(*dates):
    """Register a trainer who is available ONLY on the given dates."""
    tr = register("trainer")
    r = requests.post(f"{TRAINER_URL}/trainers", headers=hdr(tr), json={
        "name": tr["name"], "user-id": tr["user-id"],
        "not-avail": [d for d in WINDOW if d not in dates],
    })
    assert r.status_code == 201, r.text
    return tr


def trainer_dates(tr):
    r = requests.get(f"{TRAINER_URL}/trainers/{tr['user-id']}/appts", headers=hdr(tr))
    assert r.status_code == 200, r.text
    return r.json()
