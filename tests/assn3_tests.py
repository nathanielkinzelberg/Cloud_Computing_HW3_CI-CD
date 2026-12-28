"""HW3 pytests, run by the workflow's test job against the live containers.

The tests follow the numbering in the assignment. They build on each other, so
they must run in order and against an empty database.
"""

import pytest
import requests

REGISTER_URL = "http://localhost:5001"
TRAINER_URL = "http://localhost:5002"

ADMIN = {"name": "admin", "role": "mngr", "user-id": 0, "API-key": "ytngh52@gb&&ubt8"}
TIMEOUT = 10

# Users registered so far, e.g. users["cust-1"] is the response of test 1
users = {}


def post_register(name, role):
    return requests.post(f"{REGISTER_URL}/register", json={"name": name, "role": role},
                         timeout=TIMEOUT)


def get_register(api_key):
    return requests.get(f"{REGISTER_URL}/register", headers={"X-Api-Key": api_key},
                        timeout=TIMEOUT)


def register_and_check(label, name, role):
    """Register a user, check the response, and remember it under `label`."""
    r = post_register(name, role)
    assert r.status_code == 201, r.text
    user = r.json()
    assert user["name"] == name
    assert user["role"] == role
    assert type(user["user-id"]) is int
    assert isinstance(user["API-key"], str) and len(user["API-key"]) == 16
    for other in users.values():
        assert user["user-id"] != other["user-id"]
        assert user["API-key"] != other["API-key"]
    users[label] = user


# 1-3: register three customers

def test_01_register_cust_1():
    register_and_check("cust-1", "Dana Levi", "cust")


def test_02_register_cust_2():
    register_and_check("cust-2", "Omer Cohen", "cust")


def test_03_register_cust_3():
    register_and_check("cust-3", "Maya Katz", "cust")


# 4-6: register three trainers

def test_04_register_trainer_1():
    register_and_check("trainer-1", "Noa Mizrahi", "trainer")


def test_05_register_trainer_2():
    register_and_check("trainer-2", "Eitan Peretz", "trainer")


def test_06_register_trainer_3():
    register_and_check("trainer-3", "Tamar Biton", "trainer")


# 7: a name can only be registered once

def test_07_register_same_name_again():
    assert post_register(users["cust-1"]["name"], "cust").status_code == 422


# 8-9: only the manager can list users

def test_08_mngr_gets_all_users():
    r = get_register(ADMIN["API-key"])
    assert r.status_code == 200, r.text
    expected = [ADMIN, *users.values()]
    assert len(expected) == 7
    assert sorted(r.json(), key=lambda u: u["user-id"]) == sorted(expected, key=lambda u: u["user-id"])


def test_09_cust_cannot_get_users():
    assert get_register(users["cust-1"]["API-key"]).status_code in (401, 403)


# 10-12: trainers report the dates they are not available

@pytest.mark.parametrize("label,not_avail", [
    pytest.param("trainer-1", ["25/11/2026", "04/12/2026", "05/12/2026"], id="10_trainer_1"),
    pytest.param("trainer-2", ["25/11/2026", "04/12/2026", "05/12/2026", "06/12/2026",
                               "07/12/2026", "08/12/2026"], id="11_trainer_2"),
    pytest.param("trainer-3", ["25/11/2026", "04/12/2026"], id="12_trainer_3"),
])
def test_10_to_12_trainer_signup(label, not_avail):
    trainer = users[label]
    r = requests.post(
        f"{TRAINER_URL}/trainers",
        json={"name": trainer["name"], "user-id": trainer["user-id"], "not-avail": not_avail},
        headers={"X-Api-Key": trainer["API-key"]}, timeout=TIMEOUT,
    )
    assert r.status_code == 201, r.text
    assert r.text.strip() == ""
