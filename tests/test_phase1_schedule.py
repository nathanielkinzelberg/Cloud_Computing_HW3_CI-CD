"""Phase 1 — schedule service (host port 5003), including its calls to trainer.

Creating exercises makes live API Ninjas requests, so .env needs a valid key.
"""

import pytest
import requests

from conftest import (ADMIN_H, ADMIN_ID, SCHEDULE_URL, hdr, register, take_date,
                      trainer_dates, trainer_on)

pytestmark = pytest.mark.usefixtures("stack")

EXERCISE_FIELDS = {"name", "type", "muscle-group", "difficulty", "exercise-code"}
APPT_FIELDS = {"appt-id", "user-id", "exercise-code", "date", "period"}


def add_exercise(name="Pushups", headers=ADMIN_H):
    return requests.post(f"{SCHEDULE_URL}/exercises", json={"name": name}, headers=headers)


@pytest.fixture(scope="module")
def exercise(stack):
    r = add_exercise()
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture(scope="module")
def code(exercise):
    return exercise["exercise-code"]


def book(user, code, day, period="morning", user_id=None, headers=None):
    body = {"date": day}
    if period is not None:
        body["period"] = period
    uid = user["user-id"] if user_id is None else user_id
    return requests.post(f"{SCHEDULE_URL}/schedule/{uid}/{code}", json=body,
                         headers=headers or hdr(user))


def appt_url(user, appt):
    return f"{SCHEDULE_URL}/schedule/{user['user-id']}/appts/{appt['appt-id']}"


# --- /exercises ------------------------------------------------------------

def test_mngr_adds_exercise_with_api_key_only(exercise):
    # HW2 bug: this returned 401 unless X-User-Id was sent too
    assert set(exercise) == EXERCISE_FIELDS
    assert exercise["name"] == "Pushups"
    assert exercise["exercise-code"] == "pus1"


def test_same_prefix_gets_next_code(code):
    r = add_exercise()
    assert r.status_code == 201, r.text
    assert r.json()["exercise-code"] == "pus2"


def test_only_mngr_adds_exercises():
    assert add_exercise(headers=hdr(register())).status_code == 401
    assert add_exercise(headers={}).status_code == 401


def test_bad_exercise_names():
    assert add_exercise("").status_code == 400
    assert add_exercise("zzz not an exercise").status_code == 422


@pytest.mark.parametrize("role", ["cust", "trainer"])
def test_any_user_lists_exercises(exercise, role):
    r = requests.get(f"{SCHEDULE_URL}/exercises", headers=hdr(register(role)))
    assert r.status_code == 200, r.text
    assert exercise in r.json()


def test_list_exercises_without_key_returns_401():
    assert requests.get(f"{SCHEDULE_URL}/exercises").status_code == 401


def test_exercise_filters(exercise):
    def get(**params):
        return requests.get(f"{SCHEDULE_URL}/exercises", params=params, headers=ADMIN_H)
    assert exercise in get(**{"muscle-group": exercise["muscle-group"]}).json()
    none = get(type="nope")
    assert (none.status_code, none.json()) == (200, [])
    assert get(owner="x").status_code == 400


def test_get_exercise_by_code(exercise, code):
    r = requests.get(f"{SCHEDULE_URL}/exercises/{code}", headers=ADMIN_H)
    assert (r.status_code, r.json()) == (200, exercise)
    assert requests.get(f"{SCHEDULE_URL}/exercises/zzz9", headers=ADMIN_H).status_code == 404


def test_deleted_exercise_is_hidden_and_not_bookable():
    code = add_exercise().json()["exercise-code"]
    url = f"{SCHEDULE_URL}/exercises/{code}"
    assert requests.delete(url, headers=hdr(register())).status_code == 401
    assert requests.delete(url, headers=ADMIN_H).status_code == 204
    assert requests.get(url, headers=ADMIN_H).status_code == 404
    assert book(register(), code, "20/11/2026").status_code == 404


# --- booking ---------------------------------------------------------------

def test_booking_reserves_a_trainer(code):
    day = take_date()
    tr, cust = trainer_on(day), register()
    r = book(cust, code, day)
    assert r.status_code == 201, r.text
    body = r.json()
    assert type(body.pop("appt-id")) is int
    assert body == {"user-id": cust["user-id"], "availability": True,
                    "exercise-code": code, "date": day, "period": "morning"}
    assert trainer_dates(tr) == [day]


def test_booking_without_period_picks_one(code):
    day = take_date()
    trainer_on(day)
    r = book(register(), code, day, period=None)
    assert r.status_code == 201, r.text
    assert r.json()["period"] in ("morning", "afternoon", "evening")


def test_no_trainer_returns_422(code):
    r = book(register(), code, take_date())
    assert (r.status_code, r.json()) == (422, {"availability": False})


def test_taken_slot_returns_422(code):
    day = take_date()
    trainer_on(day), trainer_on(day)
    assert book(register(), code, day).status_code == 201
    r = book(register(), code, day)
    assert (r.status_code, r.json()) == (422, {"availability": False})


def test_fourth_appointment_returns_422(code):
    days = [take_date() for _ in range(4)]
    trainer_on(*days)
    cust = register()
    assert [book(cust, code, d).status_code for d in days] == [201, 201, 201, 422]


def test_who_may_book(code):
    a, b, tr = register(), register(), register("trainer")
    assert book(a, code, "20/11/2026", user_id=b["user-id"]).status_code == 401
    assert book(tr, code, "20/11/2026").status_code == 401
    assert book(None, code, "20/11/2026", user_id=ADMIN_ID, headers=ADMIN_H).status_code == 401


@pytest.mark.parametrize("day,period,status", [
    ("2026-11-20", "morning", 400), ("20/11/2026", "night", 400),
    ("14/11/2026", "morning", 422), ("16/12/2026", "morning", 422),
])
def test_bad_date_or_period(code, day, period, status):
    assert book(register(), code, day, period).status_code == status


# --- managing an appointment -----------------------------------------------

def test_get_update_delete_appointment(code):
    day1, day2 = take_date(), take_date()
    tr, cust = trainer_on(day1, day2), register()
    appt = book(cust, code, day1).json()
    url = appt_url(cust, appt)

    r = requests.get(url, headers=hdr(cust))
    assert r.status_code == 200 and set(r.json()) == APPT_FIELDS
    assert requests.get(url, headers=hdr(register())).status_code == 401

    # same date, new period: the trainer keeps the date
    r = requests.put(url, json={"date": day1, "period": "evening"}, headers=hdr(cust))
    assert r.status_code == 200, r.text
    assert (r.json()["appt-id"], r.json()["period"]) == (appt["appt-id"], "evening")
    assert trainer_dates(tr) == [day1]

    # new date: the old one is released
    r = requests.put(url, json={"date": day2, "period": "evening"}, headers=hdr(cust))
    assert r.status_code == 200, r.text
    assert trainer_dates(tr) == [day2]

    assert requests.delete(url, headers=hdr(cust)).status_code == 204
    assert trainer_dates(tr) == []
    assert requests.get(url, headers=hdr(cust)).status_code == 404


# --- GET /schedule ---------------------------------------------------------

def test_mngr_lists_schedule(code):
    day = take_date()
    trainer_on(day)
    cust = register()
    appt = book(cust, code, day).json()
    del appt["availability"]

    def get(headers=ADMIN_H, **params):
        return requests.get(f"{SCHEDULE_URL}/schedule", params=params, headers=headers)
    assert appt in get().json()
    assert appt in get(**{"exercise-code": code}).json()
    assert get(**{"exercise-code": "zzz9"}).json() == []
    assert get(owner="x").status_code == 400
    assert get(headers=hdr(cust)).status_code == 401
