"""Phase 2 — Docker Compose: ports, readiness check, health check."""

import json
import re
import time
from datetime import datetime

import pytest
import requests
import yaml

from conftest import REGISTER_URL, ROOT, SCHEDULE_URL, TRAINER_URL, compose, docker

SERVICES = ("register", "trainer", "schedule")
MONGOS = ("mongo-registry", "mongo-exercises")


@pytest.fixture(scope="module")
def services():
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]


def state(service):
    cid = compose("ps", "-a", "-q", service).stdout.strip()
    assert cid, f"no container for {service}"
    return json.loads(docker("inspect", cid).stdout)[0]["State"]


def started_at(service):
    # Docker prints nanoseconds; keep whole seconds plus microseconds
    return datetime.fromisoformat(re.sub(r"\.(\d{1,6})\d*Z$", r".\1", state(service)["StartedAt"]))


# --- the file matches the slides -------------------------------------------

@pytest.mark.parametrize("mongo", MONGOS)
def test_mongo_readiness_check(services, mongo):
    assert services[mongo]["image"].split(":")[0] == "mongo"
    assert services[mongo]["healthcheck"] == {
        "test": ["CMD", "mongosh", "--eval", "db.adminCommand('ping')"],
        "interval": "10s", "timeout": "5s", "retries": 5, "start_period": "30s",
    }


def test_trainer_health_check(services):
    check = dict(services["trainer"]["healthcheck"])
    test = check.pop("test")
    assert check == {"interval": "30s", "timeout": "5s", "retries": 3, "start_period": "20s"}
    # -f makes curl fail on HTTP errors; the URL uses the container port
    assert "curl" in test and "-f" in test
    assert test[-1] == "http://localhost:8000/health"


@pytest.mark.parametrize("service,mongo", [
    ("register", "mongo-registry"), ("trainer", "mongo-registry"), ("schedule", "mongo-exercises"),
])
def test_service_uses_and_waits_for_its_mongo(services, service, mongo):
    svc = services[service]
    assert svc["depends_on"][mongo]["condition"] == "service_healthy"
    assert f"MONGO_HOST={mongo}" in svc["environment"]


@pytest.mark.parametrize("service", SERVICES)
def test_image_is_named_and_built_from_app(services, service):
    assert services[service]["image"] == f"gym-{service}"
    assert services[service]["build"] == f"./app/{service}"


# --- the running stack -----------------------------------------------------

@pytest.mark.parametrize("service", SERVICES + MONGOS)
def test_container_is_running(stack, service):
    assert state(service)["Running"] is True


@pytest.mark.parametrize("service", MONGOS + ("trainer",))
def test_container_becomes_healthy(stack, service):
    deadline = time.time() + 60
    while time.time() < deadline:
        status = state(service)["Health"]["Status"]
        if status != "starting":
            break
        time.sleep(2)
    assert status == "healthy"


def test_register_started_after_mongo_was_ready(stack):
    # The first ping only runs a few seconds after MongoDB starts, so without
    # the readiness check both containers would start almost together.
    gap = (started_at("register") - started_at("mongo-registry")).total_seconds()
    assert gap >= 3


@pytest.mark.parametrize("url,status", [
    (f"{REGISTER_URL}/register", 401), (f"{TRAINER_URL}/health", 200),
    (f"{SCHEDULE_URL}/exercises", 401),
])
def test_host_port_reaches_the_right_service(stack, url, status):
    assert requests.get(url, timeout=5).status_code == status
