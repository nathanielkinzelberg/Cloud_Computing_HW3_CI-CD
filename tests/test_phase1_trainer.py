"""Phase 1 — trainer service (host port 5002)."""

import pytest
import requests

from conftest import TRAINER_URL, WINDOW, hdr, register, trainer_on

pytestmark = pytest.mark.usefixtures("stack")


def post(user, headers=None, **overrides):
    # Unavailable on every date, so these trainers never affect booking tests
    body = {"name": user["name"], "user-id": user["user-id"], "not-avail": WINDOW, **overrides}
    return requests.post(f"{TRAINER_URL}/trainers", json=body,
                         headers=hdr(user) if headers is None else headers)


# --- GET /health -----------------------------------------------------------

def test_health():
    r = requests.get(f"{TRAINER_URL}/health")
    assert r.status_code == 200
    assert r.text.strip() == "I am healthy"


# --- POST /trainers --------------------------------------------------------

def test_trainer_signup_with_api_key_only():
    # HW2 bug: this returned 401 unless X-User-Id was sent too
    r = post(register("trainer"))
    assert r.status_code == 201, r.text
    assert r.text == ""


def test_second_signup_returns_422():
    tr = register("trainer")
    assert post(tr).status_code == 201
    assert post(tr).status_code == 422


def test_cust_cannot_sign_up_as_trainer():
    assert post(register("cust")).status_code == 401


def test_signup_without_or_with_unknown_key_returns_401():
    tr = register("trainer")
    assert post(tr, headers={}).status_code == 401
    assert post(tr, headers={"X-Api-Key": "wrong-key-123456"}).status_code == 401


def test_signup_with_another_trainers_id_returns_401():
    a, b = register("trainer"), register("trainer")
    assert post(a, **{"user-id": b["user-id"]}).status_code == 401


@pytest.mark.parametrize("missing", ["name", "user-id", "not-avail"])
def test_signup_missing_field_returns_400(missing):
    tr = register("trainer")
    body = {"name": tr["name"], "user-id": tr["user-id"], "not-avail": WINDOW}
    del body[missing]
    r = requests.post(f"{TRAINER_URL}/trainers", json=body, headers=hdr(tr))
    assert r.status_code == 400


# --- GET /trainers/{user-id}/appts -----------------------------------------

def test_new_trainer_has_no_appointments():
    tr = trainer_on()
    r = requests.get(f"{TRAINER_URL}/trainers/{tr['user-id']}/appts", headers=hdr(tr))
    assert (r.status_code, r.json()) == (200, [])


def test_trainer_cannot_read_anothers_appointments():
    a, b = trainer_on(), trainer_on()
    r = requests.get(f"{TRAINER_URL}/trainers/{a['user-id']}/appts", headers=hdr(b))
    assert r.status_code == 401
