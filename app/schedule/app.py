import os
import re
import requests
from datetime import datetime, date
from functools import wraps
from flask import Flask, request, jsonify
from pymongo import MongoClient

app = Flask(__name__)

MONGO_HOST = os.getenv("MONGO_HOST", "mongo-exercises")
MONGO_PORT = int(os.getenv("MONGO_PORT", 27017))
client = MongoClient(MONGO_HOST, MONGO_PORT)
db = client["schedule_db"]
exercises_col = db["exercises"]
appointments_col = db["appointments"]
counters_col = db["counters"]

exercises_col.create_index("exercise_code", unique=True)

REGISTER_URL = os.getenv("REGISTER_URL", "http://register:8000")
TRAINER_URL = os.getenv("TRAINER_URL", "http://trainer:8000")
API_NINJAS_KEY = os.getenv("API_NINJAS_KEY")

VALID_PERIODS = ("morning", "afternoon", "evening")
SCHEDULE_WINDOW_START = date(2026, 11, 15)
SCHEDULE_WINDOW_END = date(2026, 12, 15)
MAX_ACTIVE_APPOINTMENTS = 3
DATE_FORMAT_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
VALID_EXERCISE_FILTERS = {"type", "muscle-group", "difficulty"}
VALID_SCHEDULE_FILTERS = {"exercise-code"}


# ---------------------------------------------------------------------------
# JSON error handlers
# ---------------------------------------------------------------------------

@app.errorhandler(404)
def handle_404(e):
    return jsonify({"error": "Not Found"}), 404


@app.errorhandler(405)
def handle_405(e):
    return jsonify({"error": "Method Not Allowed"}), 405


@app.errorhandler(500)
def handle_500(e):
    return jsonify({"error": "Internal Server Error"}), 500


# ---------------------------------------------------------------------------
# Auth helpers — validate via register MS
# ---------------------------------------------------------------------------

def _validate_caller(req):
    """Return (user_id, role) for the X-Api-Key header, or None."""
    key = req.headers.get("X-Api-Key")
    if not key:
        return None
    try:
        resp = requests.post(f"{REGISTER_URL}/validate", json={"API-key": key}, timeout=5)
    except requests.RequestException:
        return None
    if resp.status_code != 200:
        return None
    return resp.json()["user-id"], resp.json()["role"]


def require_auth(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        result = _validate_caller(request)
        if result is None:
            return jsonify({"error": "Unauthorized"}), 401
        caller_id, role = result
        return f(*args, caller_id=caller_id, role=role, **kwargs)
    return wrapper


def require_mngr(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        result = _validate_caller(request)
        if result is None:
            return jsonify({"error": "Unauthorized"}), 401
        caller_id, role = result
        if role != "mngr":
            return jsonify({"error": "Unauthorized"}), 401
        return f(*args, caller_id=caller_id, role=role, **kwargs)
    return wrapper


# ---------------------------------------------------------------------------
# API Ninjas helper
# ---------------------------------------------------------------------------

def _lookup_exercise(name):
    try:
        response = requests.get(
            "https://api.api-ninjas.com/v1/exercises",
            headers={"X-Api-Key": API_NINJAS_KEY},
            params={"name": name},
            timeout=10,
        )
    except requests.RequestException:
        return None, 502
    if response.status_code != 200:
        return None, 502
    for ex in response.json():
        if ex["name"].lower() == name.lower():
            return {"type": ex["type"], "muscle-group": ex["muscle"], "difficulty": ex["difficulty"]}, 200
    return None, 422


# ---------------------------------------------------------------------------
# Exercise code generation (counter stored in MongoDB for persistence)
# ---------------------------------------------------------------------------

def _generate_exercise_code(name):
    prefix = name[:3].lower() if len(name) >= 3 else (name.lower() + "aaa")[:3]
    result = counters_col.find_one_and_update(
        {"_id": f"prefix_{prefix}"},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=True,
    )
    return f"{prefix}{result['seq']}"


# ---------------------------------------------------------------------------
# Date / booking helpers
# ---------------------------------------------------------------------------

def _parse_date(date_str):
    if not isinstance(date_str, str) or not DATE_FORMAT_RE.match(date_str):
        return None
    try:
        return datetime.strptime(date_str, "%d/%m/%Y").date()
    except ValueError:
        return None


def _validate_booking_input(date_str, period):
    parsed = _parse_date(date_str)
    if parsed is None:
        return {"error": "Bad Request"}, 400
    if period is not None and period not in VALID_PERIODS:
        return {"error": "Bad Request"}, 400
    if not (SCHEDULE_WINDOW_START <= parsed <= SCHEDULE_WINDOW_END):
        return {"error": "Date outside booking window"}, 422
    return None, None


def _next_appt_id(user_id):
    result = counters_col.find_one_and_update(
        {"_id": f"appt_{user_id}"},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=True,
    )
    return result["seq"]


def _find_booking_conflict(user_id, exercise_code, date_str, period, ignore_appt_id=None):
    # Rule 1: global slot
    slot_query = {
        "exercise_code": exercise_code,
        "date": date_str,
        "period": period,
    }
    if ignore_appt_id is not None:
        slot_query["appt_id"] = {"$ne": ignore_appt_id}
        slot_query["$or"] = [{"user_id": {"$ne": user_id}}, {"appt_id": {"$ne": ignore_appt_id}}]
        # simpler: just exclude the specific appointment being replaced
        slot_query = {
            "exercise_code": exercise_code,
            "date": date_str,
            "period": period,
            "$nor": [{"user_id": user_id, "appt_id": ignore_appt_id}],
        }
    if appointments_col.find_one(slot_query):
        return "slot taken"

    # Rule 2: user already has a different exercise in that date+period
    user_period_query = {
        "user_id": user_id,
        "date": date_str,
        "period": period,
    }
    if ignore_appt_id is not None:
        user_period_query["appt_id"] = {"$ne": ignore_appt_id}
    if appointments_col.find_one(user_period_query):
        return "user already booked in this period"

    # Rule 3: 3 active appointments max
    count_query = {"user_id": user_id}
    if ignore_appt_id is not None:
        count_query["appt_id"] = {"$ne": ignore_appt_id}
    if appointments_col.count_documents(count_query) >= MAX_ACTIVE_APPOINTMENTS:
        return "appointment limit reached"

    return None


def _get_available_trainer(date_str):
    """Ask trainer MS for an available trainer on date_str. Returns trainer user_id or None."""
    try:
        resp = requests.get(
            f"{TRAINER_URL}/trainers/avail-dates",
            params={"date": date_str},
            timeout=5,
        )
    except requests.RequestException:
        return None
    if resp.status_code != 200:
        return None
    entries = resp.json()
    if not entries:
        return None
    return entries[0]["user-id"]


def _reserve_trainer(trainer_id, date_str):
    """POST to trainer MS to book trainer for date_str. Returns True on success."""
    try:
        resp = requests.post(
            f"{TRAINER_URL}/trainers/{trainer_id}/appts",
            json={"date": date_str},
            timeout=5,
        )
    except requests.RequestException:
        return False
    return resp.status_code == 200 and resp.json().get("success") is True


def _release_trainer(trainer_id, date_str):
    """PUT to trainer MS to remove trainer's booking on date_str."""
    try:
        requests.put(
            f"{TRAINER_URL}/trainers/{trainer_id}/appts",
            json={"add-date": None, "remove-date": date_str},
            timeout=5,
        )
    except requests.RequestException:
        pass


# ---------------------------------------------------------------------------
# /exercises
# ---------------------------------------------------------------------------

@app.route("/exercises", methods=["POST"])
@require_mngr
def add_exercise(caller_id, role):
    data = request.get_json(silent=True)
    if (not isinstance(data, dict)
            or set(data) != {"name"}
            or not isinstance(data["name"], str)):
        return jsonify({"error": "Bad Request"}), 400
    name = data["name"]
    if not name:
        return jsonify({"error": "Bad Request"}), 400

    details, status = _lookup_exercise(name)
    if status != 200:
        return jsonify({"error": "Exercise not found" if status == 422 else "Bad Gateway"}), status

    code = _generate_exercise_code(name)
    doc = {"exercise_code": code, "name": name, "deleted": False, **details}
    exercises_col.insert_one(doc)

    return jsonify({
        "name": name,
        "type": details["type"],
        "muscle-group": details["muscle-group"],
        "difficulty": details["difficulty"],
        "exercise-code": code,
    }), 201


@app.route("/exercises", methods=["GET"])
@require_auth
def list_exercises(caller_id, role):
    params = request.args
    for key in params:
        if key not in VALID_EXERCISE_FILTERS:
            return jsonify({"error": "Bad Request"}), 400

    query = {"deleted": False}
    for key, value in params.items():
        query[key] = value

    result = [
        {
            "name": e["name"],
            "type": e["type"],
            "muscle-group": e["muscle-group"],
            "difficulty": e["difficulty"],
            "exercise-code": e["exercise_code"],
        }
        for e in exercises_col.find(query, {"_id": 0})
    ]
    return jsonify(result), 200


@app.route("/exercises/<exercise_code>", methods=["GET"])
@require_auth
def get_exercise(exercise_code, caller_id, role):
    ex = exercises_col.find_one({"exercise_code": exercise_code, "deleted": False})
    if ex is None:
        return jsonify({"error": "Not Found"}), 404
    return jsonify({
        "name": ex["name"],
        "type": ex["type"],
        "muscle-group": ex["muscle-group"],
        "difficulty": ex["difficulty"],
        "exercise-code": ex["exercise_code"],
    }), 200


@app.route("/exercises/<exercise_code>", methods=["DELETE"])
@require_mngr
def delete_exercise(exercise_code, caller_id, role):
    result = exercises_col.update_one(
        {"exercise_code": exercise_code, "deleted": False},
        {"$set": {"deleted": True}}
    )
    if result.matched_count == 0:
        return jsonify({"error": "Not Found"}), 404
    return "", 204


# ---------------------------------------------------------------------------
# /schedule/{user-id}/{exercise-code}
# ---------------------------------------------------------------------------

@app.route("/schedule/<int:user_id>/<exercise_code>", methods=["POST"])
@require_auth
def book_schedule(user_id, exercise_code, caller_id, role):
    if caller_id != user_id:
        return jsonify({"error": "Unauthorized"}), 401
    if role != "cust":
        return jsonify({"error": "Unauthorized"}), 401

    ex = exercises_col.find_one({"exercise_code": exercise_code})
    if ex is None:
        return jsonify({"error": "Not Found"}), 404
    if ex.get("deleted"):
        return jsonify({"error": "Not Found"}), 404

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not set(data) <= {"date", "period"}:
        return jsonify({"error": "Bad Request"}), 400
    if "date" not in data or not isinstance(data["date"], str):
        return jsonify({"error": "Bad Request"}), 400

    date_str = data["date"]
    period = data.get("period")
    err, status = _validate_booking_input(date_str, period)
    if err:
        return jsonify(err), status

    if period is None:
        period = next(
            (p for p in VALID_PERIODS
             if _find_booking_conflict(user_id, exercise_code, date_str, p) is None),
            None,
        )
        if period is None:
            return jsonify({"availability": False}), 422
    else:
        if _find_booking_conflict(user_id, exercise_code, date_str, period) is not None:
            return jsonify({"availability": False}), 422

    trainer_id = _get_available_trainer(date_str)
    if trainer_id is None:
        return jsonify({"availability": False}), 422
    if not _reserve_trainer(trainer_id, date_str):
        return jsonify({"availability": False}), 422

    appt_id = _next_appt_id(user_id)
    appointments_col.insert_one({
        "user_id": user_id,
        "appt_id": appt_id,
        "exercise_code": exercise_code,
        "date": date_str,
        "period": period,
        "trainer_id": trainer_id,
    })

    return jsonify({
        "appt-id": appt_id,
        "user-id": user_id,
        "availability": True,
        "exercise-code": exercise_code,
        "date": date_str,
        "period": period,
    }), 201


# ---------------------------------------------------------------------------
# /schedule/{user-id}/appts/{appt-id}
# ---------------------------------------------------------------------------

@app.route("/schedule/<int:user_id>/appts/<int:appt_id>", methods=["GET"])
@require_auth
def get_appointment(user_id, appt_id, caller_id, role):
    if caller_id != user_id:
        return jsonify({"error": "Unauthorized"}), 401
    appt = appointments_col.find_one({"user_id": user_id, "appt_id": appt_id})
    if appt is None:
        return jsonify({"error": "Not Found"}), 404
    return jsonify({
        "appt-id": appt["appt_id"],
        "user-id": user_id,
        "exercise-code": appt["exercise_code"],
        "date": appt["date"],
        "period": appt["period"],
    }), 200


@app.route("/schedule/<int:user_id>/appts/<int:appt_id>", methods=["PUT"])
@require_auth
def update_appointment(user_id, appt_id, caller_id, role):
    if caller_id != user_id:
        return jsonify({"error": "Unauthorized"}), 401

    appt = appointments_col.find_one({"user_id": user_id, "appt_id": appt_id})
    if appt is None:
        return jsonify({"error": "Not Found"}), 404

    # Check exercise still exists (not deleted) for the rebooking
    ex = exercises_col.find_one({"exercise_code": appt["exercise_code"]})
    if ex is None or ex.get("deleted"):
        return jsonify({"availability": False}), 422

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not set(data) <= {"date", "period"}:
        return jsonify({"error": "Bad Request"}), 400
    if "date" not in data or not isinstance(data["date"], str):
        return jsonify({"error": "Bad Request"}), 400

    date_str = data["date"]
    period = data.get("period")
    err, status = _validate_booking_input(date_str, period)
    if err:
        return jsonify(err), status

    exercise_code = appt["exercise_code"]
    old_date = appt["date"]
    old_period = appt["period"]
    old_trainer = appt["trainer_id"]

    if period is None:
        period = next(
            (p for p in VALID_PERIODS
             if _find_booking_conflict(user_id, exercise_code, date_str, p,
                                       ignore_appt_id=appt_id) is None),
            None,
        )
        if period is None:
            return jsonify({"availability": False}), 422
    else:
        if _find_booking_conflict(user_id, exercise_code, date_str, period,
                                  ignore_appt_id=appt_id) is not None:
            return jsonify({"availability": False}), 422

    # Determine trainer for the new slot
    if date_str == old_date:
        # Same date, different period — keep same trainer, no trainer MS change needed
        new_trainer = old_trainer
        trainer_updated = True
    else:
        # Different date — find new trainer and swap
        new_trainer = _get_available_trainer(date_str)
        if new_trainer is None:
            return jsonify({"availability": False}), 422
        # Reserve new trainer date
        if not _reserve_trainer(new_trainer, date_str):
            return jsonify({"availability": False}), 422
        # Release old trainer date
        _release_trainer(old_trainer, old_date)
        trainer_updated = True

    appointments_col.update_one(
        {"user_id": user_id, "appt_id": appt_id},
        {"$set": {"date": date_str, "period": period, "trainer_id": new_trainer}},
    )

    return jsonify({
        "appt-id": appt_id,
        "user-id": user_id,
        "availability": True,
        "exercise-code": exercise_code,
        "date": date_str,
        "period": period,
    }), 200


@app.route("/schedule/<int:user_id>/appts/<int:appt_id>", methods=["DELETE"])
@require_auth
def delete_appointment(user_id, appt_id, caller_id, role):
    if caller_id != user_id:
        return jsonify({"error": "Unauthorized"}), 401
    appt = appointments_col.find_one({"user_id": user_id, "appt_id": appt_id})
    if appt is None:
        return jsonify({"error": "Not Found"}), 404
    appointments_col.delete_one({"user_id": user_id, "appt_id": appt_id})
    _release_trainer(appt["trainer_id"], appt["date"])
    return "", 204


# ---------------------------------------------------------------------------
# /schedule (mngr)
# ---------------------------------------------------------------------------

@app.route("/schedule", methods=["GET"])
@require_mngr
def list_schedule(caller_id, role):
    params = request.args
    for key in params:
        if key not in VALID_SCHEDULE_FILTERS:
            return jsonify({"error": "Bad Request"}), 400

    query = {}
    code_filter = params.get("exercise-code")
    if code_filter:
        query["exercise_code"] = code_filter

    result = [
        {
            "appt-id": a["appt_id"],
            "user-id": a["user_id"],
            "exercise-code": a["exercise_code"],
            "date": a["date"],
            "period": a["period"],
        }
        for a in appointments_col.find(query, {"_id": 0})
    ]
    return jsonify(result), 200


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
