"""Phase 1 — register service (host port 5001)."""

import pytest
import requests

from conftest import ADMIN_H, ADMIN_ID, ADMIN_KEY, REGISTER_URL, hdr, rand_name, register

pytestmark = pytest.mark.usefixtures("stack")


def post(body):
    return requests.post(f"{REGISTER_URL}/register", json=body)


def validate(user_id, key):
    return requests.post(f"{REGISTER_URL}/validate/{user_id}", json={"API-key": key})


# --- POST /register --------------------------------------------------------

@pytest.mark.parametrize("role", ["cust", "trainer"])
def test_register_returns_201_and_shape(role):
    name = rand_name(role)
    r = post({"name": name, "role": role})
    assert r.status_code == 201, r.text
    body = r.json()
    assert set(body) == {"name", "role", "user-id", "API-key"}
    assert (body["name"], body["role"]) == (name, role)
    assert type(body["user-id"]) is int and body["user-id"] != ADMIN_ID
    assert isinstance(body["API-key"], str) and len(body["API-key"]) == 16


def test_ids_and_keys_are_unique():
    users = [register() for _ in range(5)]
    assert len({u["user-id"] for u in users}) == 5
    assert len({u["API-key"] for u in users}) == 5


@pytest.mark.parametrize("body", [
    {}, {"name": "x"}, {"role": "cust"}, {"name": "", "role": "cust"},
    {"name": 5, "role": "cust"}, {"name": "x", "role": "boss"}, {"name": "x", "role": "mngr"},
])
def test_invalid_body_returns_400(body):
    assert post(body).status_code == 400


@pytest.mark.parametrize("second_role", ["cust", "trainer"])
def test_duplicate_name_returns_422(second_role):
    user = register("cust")
    assert post({"name": user["name"], "role": second_role}).status_code == 422


def test_name_with_regex_characters():
    # HW2 bug: the name went into a regex unescaped, so "(" caused a 500
    name = rand_name("Dan (")
    assert post({"name": name, "role": "cust"}).status_code == 201
    assert post({"name": name, "role": "cust"}).status_code == 422


def test_dot_in_name_is_not_a_wildcard():
    # HW2 bug: "a.b" was rejected as a duplicate of "axb"
    base = rand_name()
    register(name=f"{base}axb")
    assert post({"name": f"{base}a.b", "role": "cust"}).status_code == 201


# --- GET /register ---------------------------------------------------------

def test_mngr_lists_all_users():
    users = [register("cust"), register("trainer")]
    r = requests.get(f"{REGISTER_URL}/register", headers=ADMIN_H)
    assert r.status_code == 200, r.text
    for u in users:
        assert u in r.json()
    admins = [u for u in r.json() if u["role"] == "mngr"]
    assert admins == [{"name": "admin", "user-id": ADMIN_ID, "role": "mngr", "API-key": ADMIN_KEY}]


@pytest.mark.parametrize("role", ["cust", "trainer"])
def test_non_mngr_cannot_list_users(role):
    r = requests.get(f"{REGISTER_URL}/register", headers=hdr(register(role)))
    assert r.status_code == 401


def test_list_users_without_key_returns_401():
    assert requests.get(f"{REGISTER_URL}/register").status_code == 401


# --- POST /validate/{user-id} ----------------------------------------------

def test_validate_returns_role():
    for role in ("cust", "trainer"):
        u = register(role)
        r = validate(u["user-id"], u["API-key"])
        assert (r.status_code, r.json()) == (200, {"role": role})
    r = validate(ADMIN_ID, ADMIN_KEY)
    assert (r.status_code, r.json()) == (200, {"role": "mngr"})


def test_validate_wrong_key_or_id_returns_401():
    a, b = register(), register()
    assert validate(a["user-id"], "wrong-key-123456").status_code == 401
    assert validate(a["user-id"], b["API-key"]).status_code == 401
    assert validate(999999, a["API-key"]).status_code == 401
