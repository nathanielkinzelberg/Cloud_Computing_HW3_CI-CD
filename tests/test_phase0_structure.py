"""Phase 0 — project structure and GitHub repository.

Static checks only: no containers are started. Run from anywhere with
    pytest -v tests/test_phase0_structure.py
"""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
SERVICES = ("register", "trainer", "schedule")


def run(*cmd):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=60)


def tracked_files():
    res = run("git", "ls-files")
    assert res.returncode == 0, res.stderr
    return res.stdout.splitlines()


@pytest.fixture(scope="module")
def workflow():
    return yaml.safe_load((ROOT / ".github/workflows/assignment3.yml").read_text())


@pytest.fixture(scope="module")
def compose():
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text())


# --- repository layout -----------------------------------------------------

def test_repo_root_is_hw3():
    res = run("git", "rev-parse", "--show-toplevel")
    assert Path(res.stdout.strip()) == ROOT


@pytest.mark.parametrize("path", [
    ".github/workflows/assignment3.yml", "docker-compose.yml", "schedule.txt",
    "tests/assn3_tests.py", ".env.example", ".gitignore",
    *(f"app/{s}/{f}" for s in SERVICES for f in ("app.py", "Dockerfile", "requirements.txt")),
])
def test_required_file_is_tracked(path):
    assert (ROOT / path).is_file()
    assert path in tracked_files()


# --- nothing private in the repo -------------------------------------------

def test_private_files_not_tracked():
    bad = [f for f in tracked_files() if Path(f).name == ".env" or f.lower().endswith(".pdf")]
    assert bad == []


def test_env_never_committed():
    res = run("git", "log", "--all", "--format=%h", "--", ".env")
    assert res.returncode == 0, res.stderr
    assert res.stdout == ""


def test_api_key_not_in_history():
    env = ROOT / ".env"
    if not env.exists():
        pytest.skip("no local .env")
    line = next(l for l in env.read_text().splitlines() if l.startswith("API_NINJAS_KEY="))
    key = line.split("=", 1)[1].strip().strip("\"'")
    assert key, "API_NINJAS_KEY is empty in .env"
    res = run("git", "log", "--all", "--format=%h", f"-S{key}")
    assert res.returncode == 0
    # Plain bool so a failure does not print the key
    clean = res.stdout == ""
    assert clean, "API key found in git history"


# --- workflow and compose skeleton -----------------------------------------

def test_workflow_name_and_trigger(workflow):
    assert workflow["name"] == "gym-scheduling"
    # YAML 1.1 parses the bare key `on` as True
    assert "push" in workflow[True]


def test_workflow_jobs_chained(workflow):
    jobs = workflow["jobs"]
    assert list(jobs) == ["build", "test", "scheduling"]
    assert jobs["test"]["needs"] in ("build", ["build"])
    needs = jobs["scheduling"]["needs"]
    assert "test" in ([needs] if isinstance(needs, str) else needs)


def test_compose_services(compose):
    assert set(SERVICES) | {"mongo-registry", "mongo-exercises"} <= set(compose["services"])


@pytest.mark.parametrize("service,port", [("register", 5001), ("trainer", 5002), ("schedule", 5003)])
def test_compose_host_port(compose, service, port):
    assert [p.split(":")[0] for p in compose["services"][service]["ports"]] == [str(port)]


# --- GitHub ----------------------------------------------------------------

def test_skeleton_pushed_to_github():
    res = run("git", "ls-remote", "--heads", "origin", "main")
    assert res.returncode == 0, res.stderr
    assert "refs/heads/main" in res.stdout


def test_api_key_secret_set():
    if shutil.which("gh") is None:
        pytest.skip("gh CLI not installed")
    res = run("gh", "secret", "list", "--json", "name", "-q", ".[].name")
    assert res.returncode == 0, res.stderr
    assert "API_NINJAS_KEY" in res.stdout.split()
