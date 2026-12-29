"""Phase 6 — the test job: start the containers, run pytest, log.txt lines 4-5.

Every scenario runs the build and test jobs locally (see local_workflow.py).
NOTE: like the other suites this deletes the local HW3 database volumes.
"""

import os
import re
import sys
from pathlib import Path

import pytest

from conftest import ROOT, compose
from local_workflow import JobRunner, load

CONTAINERS = ("register", "trainer", "schedule", "mongo-registry", "mongo-exercises")


def base_env():
    # The steps call plain `pytest` and `pip`; use the ones of this virtualenv
    env = {k: v for k, v in os.environ.items() if k != "API_NINJAS_KEY"}
    env["PATH"] = f"{Path(sys.executable).parent}:{env['PATH']}"
    return env


def secrets():
    line = next(l for l in (ROOT / ".env").read_text().splitlines()
                if l.startswith("API_NINJAS_KEY="))
    return {"API_NINJAS_KEY": line.split("=", 1)[1].strip().strip("\"'")}


class Result:
    def __init__(self, tmp, change=None):
        artifacts = tmp / "artifacts"
        build = JobRunner("build", tmp / "build", artifacts, base_env(), secrets(), change).run()
        assert not build.failed, build.output[-3000:]
        compose("down", "-v")               # a GitHub runner starts with no containers
        try:
            self.job = JobRunner("test", tmp / "test", artifacts, base_env(), secrets(), change).run()
        finally:
            compose("down", "-v")
            for f in tmp.rglob("images.tar.gz"):
                f.unlink()
        self.log = (artifacts / "log.txt/log.txt").read_text().splitlines()
        results = artifacts / "assn3_test_results.txt/assn3_test_results.txt"
        self.results = results.read_text() if results.exists() else None


def line_4(*failed):
    return " ".join(f"Container {c} failed to run;" if c in failed
                    else f"Container {c} up and running;" for c in CONTAINERS)


def edit(path, old, new):
    def change(ws):
        text = (ws / path).read_text()
        assert old in text
        (ws / path).write_text(text.replace(old, new))
    return change


@pytest.fixture(scope="module", autouse=True)
def restore_images():
    yield
    compose("build")        # scenarios leave broken gym-* images behind


# --- normal run ------------------------------------------------------------

@pytest.fixture(scope="module")
def good(tmp_path_factory):
    return Result(tmp_path_factory.mktemp("good"))


def test_job_succeeds(good):
    assert not good.job.failed, good.job.output[-3000:]


def test_log_has_all_five_lines(good):
    assert len(good.log) == 5
    assert good.log[1] == "Nathaniel Kinzelberg"
    assert good.log[2].count("successfully built;") == 3
    assert good.log[3] == line_4()
    assert good.log[4] == "All pytests succeeded;"


def test_results_file_is_verbose_pytest_output(good):
    assert len(re.findall(r"^tests/assn3_tests\.py::\S+ PASSED", good.results, re.M)) == 12
    assert "12 passed" in good.results


def test_api_key_is_not_printed(good):
    clean = secrets()["API_NINJAS_KEY"] not in good.job.output
    assert clean, "API key found in the job output"


def test_images_are_not_rebuilt():
    text = "\n".join(s.get("run", "") for s in load()["jobs"]["test"]["steps"])
    text += (ROOT / "scripts/start_app.sh").read_text()
    assert "--no-build" in text
    assert "docker build" not in text and "--build" not in text


# --- the tester changes code so tests fail ---------------------------------

def test_failing_pytest(tmp_path):
    r = Result(tmp_path, edit("app/register/app.py",
                              'return jsonify({"error": "User already registered"}), 422',
                              'return jsonify({"error": "User already registered"}), 409'))
    assert r.job.failed, "job must fail so that the scheduling job does not run"
    assert r.log[3:] == [line_4(), "pytests failed;"]
    assert "test_07_register_same_name_again FAILED" in r.results
    assert "1 failed, 11 passed" in r.results


# --- containers that do not start ------------------------------------------

def test_crashing_service_that_pytest_does_not_notice(tmp_path):
    r = Result(tmp_path, edit("app/schedule/app.py", "import os\n", "import os\nos._exit(1)\n"))
    assert r.job.failed
    assert r.log[3:] == [line_4("schedule"), "All pytests succeeded;"]
    assert "12 passed" in r.results


def test_crashing_register(tmp_path):
    r = Result(tmp_path, edit("app/register/app.py", "import os\n", "import os\nos._exit(1)\n"))
    assert r.job.failed
    assert r.log[3:] == [line_4("register"), "pytests failed;"]
    assert r.results is not None


def test_crashing_mongo_also_stops_its_service(tmp_path):
    r = Result(tmp_path, edit("docker-compose.yml", "  mongo-exercises:\n    image: mongo:7\n",
                              "  mongo-exercises:\n    image: mongo:7\n    command: [\"false\"]\n"))
    assert r.job.failed
    assert r.log[3] == line_4("schedule", "mongo-exercises")


# --- the tester replaces assn3_tests.py ------------------------------------

def test_replaced_tests_are_the_ones_that_run(tmp_path):
    def change(ws):
        (ws / "tests/assn3_tests.py").write_text(
            "import requests\n\n\n"
            "def test_from_the_tester():\n"
            "    r = requests.get('http://localhost:5002/health')\n"
            "    assert r.text == 'I am healthy'\n")
    r = Result(tmp_path, change)
    assert not r.job.failed, r.job.output[-3000:]
    assert "test_from_the_tester PASSED" in r.results and "1 passed" in r.results
    assert r.log[4] == "All pytests succeeded;"
