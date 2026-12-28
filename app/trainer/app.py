import os
import requests
from functools import wraps
from flask import Flask, request, jsonify
from pymongo import MongoClient

app = Flask(__name__)

MONGO_HOST = os.getenv("MONGO_HOST", "mongo-registry")
MONGO_PORT = int(os.getenv("MONGO_PORT", 27017))
client = MongoClient(MONGO_HOST, MONGO_PORT)
db = client["trainer_db"]
trainers_col = db["trainers"]

trainers_col.create_index("user_id", unique=True)

REGISTER_URL = os.getenv("REGISTER_URL", "http://register:8000")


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
# Auth helpers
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


# ---------------------------------------------------------------------------
# /health  (Docker Compose health check — no auth)
# ---------------------------------------------------------------------------

@app.route("/health", methods=["GET"])
def health():
    return "I am healthy", 200


# ---------------------------------------------------------------------------
# /trainers  (POST — trainer registers themselves)
# ---------------------------------------------------------------------------

@app.route("/trainers", methods=["POST"])
@require_auth
def register_trainer(caller_id, role):
    if role != "trainer":
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json(silent=True)
    if (not isinstance(data, dict)
            or not {"name", "user-id", "not-avail"} <= set(data)
            or not isinstance(data["name"], str)
            or not isinstance(data["user-id"], int)
            or not isinstance(data["not-avail"], list)):
        return jsonify({"error": "Bad Request"}), 400

    if data["user-id"] != caller_id:
        return jsonify({"error": "Unauthorized"}), 401

    if trainers_col.find_one({"user_id": caller_id}):
        return jsonify({"error": "Trainer already registered"}), 422

    trainers_col.insert_one({
        "user_id": caller_id,
        "name": data["name"],
        "not_avail": data["not-avail"],
        "scheduled_dates": [],
    })
    return "", 201


# ---------------------------------------------------------------------------
# /trainers/{user-id}/appts
# ---------------------------------------------------------------------------

@app.route("/trainers/<int:user_id>/appts", methods=["GET"])
@require_auth
def get_trainer_appts(user_id, caller_id, role):
    if caller_id != user_id:
        return jsonify({"error": "Unauthorized"}), 401
    trainer = trainers_col.find_one({"user_id": user_id})
    if trainer is None:
        return jsonify({"error": "Not Found"}), 404
    return jsonify(trainer["scheduled_dates"]), 200


@app.route("/trainers/<int:user_id>/appts", methods=["POST"])
def add_trainer_appt(user_id):
    """Called only by schedule MS — no user auth needed."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "date" not in data:
        return jsonify({"success": False}), 422

    date_str = data["date"]
    trainer = trainers_col.find_one({"user_id": user_id})
    if trainer is None:
        return jsonify({"success": False}), 422

    if date_str in trainer.get("not_avail", []):
        return jsonify({"success": False}), 422
    if date_str in trainer.get("scheduled_dates", []):
        return jsonify({"success": False}), 422

    trainers_col.update_one(
        {"user_id": user_id},
        {"$push": {"scheduled_dates": date_str}}
    )
    return jsonify({"success": True}), 200


@app.route("/trainers/<int:user_id>/appts", methods=["PUT"])
def update_trainer_appt(user_id):
    """Called only by schedule MS — no user auth needed."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"success": False}), 422

    add_date = data.get("add-date")
    remove_date = data.get("remove-date")

    # Exactly one must be non-null
    if (add_date is None) == (remove_date is None):
        return jsonify({"success": False}), 422

    trainer = trainers_col.find_one({"user_id": user_id})
    if trainer is None:
        return jsonify({"success": False}), 422

    if add_date is not None:
        if add_date in trainer.get("not_avail", []):
            return jsonify({"success": False}), 422
        if add_date in trainer.get("scheduled_dates", []):
            return jsonify({"success": False}), 422
        trainers_col.update_one({"user_id": user_id}, {"$push": {"scheduled_dates": add_date}})
    else:
        if remove_date not in trainer.get("scheduled_dates", []):
            return jsonify({"success": False}), 422
        trainers_col.update_one({"user_id": user_id}, {"$pull": {"scheduled_dates": remove_date}})

    return jsonify({"success": True}), 200


# ---------------------------------------------------------------------------
# /trainers/avail-dates  (internal call from schedule MS — no auth)
# ---------------------------------------------------------------------------

@app.route("/trainers/avail-dates", methods=["GET"])
def avail_dates():
    date_filter = request.args.get("date")
    for key in request.args:
        if key != "date":
            return jsonify({"error": "Bad Request"}), 400

    result = []
    for trainer in trainers_col.find():
        # A trainer is available on a date if they have POSTed to /trainers
        # AND the date is not in not_avail AND the date is not in scheduled_dates
        not_avail = trainer.get("not_avail", [])
        scheduled = trainer.get("scheduled_dates", [])
        tid = trainer["user_id"]

        if date_filter:
            if date_filter not in not_avail and date_filter not in scheduled:
                result.append({"user-id": tid, "date": date_filter})
        else:
            # Return one available entry per trainer per available date
            # (we return all dates they're not blocked on — within the booking window)
            # For efficiency, just return one entry per available trainer for the query
            result.append({"user-id": tid, "not-avail": not_avail, "scheduled": scheduled})

    # When no date filter: return one available trainer per date in the booking window
    if not date_filter:
        from datetime import date, timedelta
        window_start = date(2026, 11, 15)
        window_end = date(2026, 12, 15)
        result = []
        seen = set()
        for trainer in trainers_col.find():
            not_avail = trainer.get("not_avail", [])
            scheduled = trainer.get("scheduled_dates", [])
            tid = trainer["user_id"]
            current = window_start
            while current <= window_end:
                ds = current.strftime("%d/%m/%Y")
                if ds not in not_avail and ds not in scheduled and ds not in seen:
                    result.append({"user-id": tid, "date": ds})
                    seen.add(ds)
                current += timedelta(days=1)

    return jsonify(result), 200


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
