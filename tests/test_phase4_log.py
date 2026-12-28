"""Phase 4 — workflow skeleton and log.txt (line formats, passing it between jobs)."""

import os
import re
import subprocess
from datetime import datetime, timedelta

import pytest

from conftest import ROOT
from local_workflow import JobRunner, load

SERVICES = ("register", "trainer", "schedule")
CONTAINERS = SERVICES + ("mongo-registry", "mongo-exercises")


def log(*args):
    res = subprocess.run(["bash", "scripts/log.sh", *args], cwd=ROOT, capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    return res.stdout


# --- line formats, exactly as in the slides --------------------------------

def test_lines_1_and_2():
    assert log("start", "2026-12-28T13:51+00:00", "Nathaniel Kinzelberg") == (
        "2026-12-28T13:51+00:00\nNathaniel Kinzelberg\n")


def test_line_3_all_built():
    assert log("images", "register=0", "trainer=0", "schedule=0") == (
        "image register successfully built; image trainer successfully built; "
        "image schedule successfully built;\n")


def test_line_3_one_failed():
    assert log("images", "register=0", "trainer=1", "schedule=0") == (
        "image register successfully built; image trainer not able to be built; "
        "image schedule successfully built;\n")


def test_line_4_all_running():
    assert log("containers", *(f"{c}=0" for c in CONTAINERS)) == (
        "Container register up and running; Container trainer up and running; "
        "Container schedule up and running; Container mongo-registry up and running; "
        "Container mongo-exercises up and running;\n")


def test_line_4_some_failed():
    assert log("containers", "register=1", "mongo-registry=0") == (
        "Container register failed to run; Container mongo-registry up and running;\n")


@pytest.mark.parametrize("status,line", [("0", "All pytests succeeded;\n"), ("1", "pytests failed;\n")])
def test_line_5(status, line):
    assert log("pytests", status) == line


def test_unknown_command_fails():
    res = subprocess.run(["bash", "scripts/log.sh", "nope"], cwd=ROOT, capture_output=True)
    assert res.returncode != 0


# --- workflow --------------------------------------------------------------

def steps(job):
    return load()["jobs"][job]["steps"]


def test_start_time_is_the_very_first_step():
    assert "date -Iminutes" in steps("build")[0]["run"]


@pytest.mark.parametrize("job", ["build", "test"])
def test_log_is_always_uploaded(job):
    uploads = [s for s in steps(job) if "upload-artifact" in s.get("uses", "")
               and s["with"]["path"] == "log.txt"]
    assert len(uploads) == 1
    assert "always()" in uploads[0]["if"]


@pytest.fixture(scope="module")
def start_steps(tmp_path_factory):
    """Run only the steps that create log.txt, plus its upload."""
    tmp = tmp_path_factory.mktemp("phase4")
    runner = JobRunner("build", tmp / "build", tmp / "artifacts", dict(os.environ))
    runner.job = {**runner.job, "steps": [
        s for s in runner.job["steps"]
        if "checkout" in s.get("uses", "") or "log.txt" in str(s.get("with", {}).get("path"))
        or "date -Iminutes" in s.get("run", "") or "log.sh start" in s.get("run", "")]}
    assert len(runner.job["steps"]) == 4
    return runner.run(), tmp / "artifacts"


def test_build_job_writes_time_and_name(start_steps):
    runner, artifacts = start_steps
    assert not runner.failed, runner.output
    lines = (artifacts / "log.txt/log.txt").read_text().splitlines()
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d[+-]\d\d:\d\d", lines[0])
    age = datetime.now().astimezone() - datetime.fromisoformat(lines[0])
    assert timedelta(0) <= age < timedelta(minutes=5)
    assert lines[1] == "Nathaniel Kinzelberg"


def test_test_job_receives_the_log():
    downloads = [s["with"]["name"] for s in steps("test") if "download-artifact" in s.get("uses", "")]
    assert "log.txt" in downloads


def test_second_upload_overwrites_the_first():
    upload = next(s for s in steps("test") if "upload-artifact" in s.get("uses", "")
                  and s["with"]["path"] == "log.txt")
    assert upload["with"]["overwrite"] is True
