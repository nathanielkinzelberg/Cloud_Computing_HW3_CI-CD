import os
import re
import secrets
import string
from functools import wraps
from flask import Flask, request, jsonify
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError

app = Flask(__name__)

MONGO_HOST = os.getenv("MONGO_HOST", "mongo-registry")
MONGO_PORT = int(os.getenv("MONGO_PORT", 27017))
client = MongoClient(MONGO_HOST, MONGO_PORT)
db = client["register_db"]
users_col = db["users"]

users_col.create_index("name", unique=True)
users_col.create_index("api_key", unique=True)

ADMIN_ID = 0
ADMIN_NAME = "admin"
ADMIN_KEY = "ytngh52@gb&&ubt8"
ADMIN_ROLE = "mngr"

VALID_ROLES = {"trainer", "cust"}


def _bootstrap_admin():
    if users_col.find_one({"user_id": ADMIN_ID}) is None:
        users_col.insert_one({
            "user_id": ADMIN_ID,
            "name": ADMIN_NAME,
            "api_key": ADMIN_KEY,
            "role": ADMIN_ROLE,
        })


_bootstrap_admin()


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

def _generate_api_key():
    alphabet = string.ascii_letters + string.digits
    while True:
        key = "".join(secrets.choice(alphabet) for _ in range(16))
        if users_col.find_one({"api_key": key}) is None:
            return key


def _next_user_id():
    """Return the next available user-id (max existing + 1, minimum 1)."""
    result = users_col.find_one(
        {"user_id": {"$gt": 0}},
        sort=[("user_id", -1)]
    )
    return (result["user_id"] + 1) if result else 1


def _resolve_caller(req):
    """Return (user_id, role) or None."""
    key = req.headers.get("X-Api-Key")
    if not key:
        return None
    user = users_col.find_one({"api_key": key})
    if user is None:
        return None
    return user["user_id"], user["role"]


def require_auth(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        result = _resolve_caller(request)
        if result is None:
            return jsonify({"error": "Unauthorized"}), 401
        caller_id, role = result
        return f(*args, caller_id=caller_id, role=role, **kwargs)
    return wrapper


def require_mngr(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        result = _resolve_caller(request)
        if result is None:
            return jsonify({"error": "Unauthorized"}), 401
        caller_id, role = result
        if role != "mngr":
            return jsonify({"error": "Unauthorized"}), 401
        return f(*args, caller_id=caller_id, role=role, **kwargs)
    return wrapper


# ---------------------------------------------------------------------------
# /register
# ---------------------------------------------------------------------------

@app.route("/register", methods=["POST"])
def register():
    data = request.get_json(silent=True)
    if (not isinstance(data, dict)
            or set(data) != {"name", "role"}
            or not isinstance(data["name"], str)
            or not isinstance(data["role"], str)):
        return jsonify({"error": "Bad Request"}), 400

    name = data["name"]
    role = data["role"]

    if not name:
        return jsonify({"error": "Bad Request"}), 400
    if role not in VALID_ROLES:
        return jsonify({"error": "Bad Request"}), 400

    if users_col.find_one({"name": {"$regex": f"^{re.escape(name)}$", "$options": "i"}}):
        return jsonify({"error": "User already registered"}), 422

    user_id = _next_user_id()
    api_key = _generate_api_key()

    try:
        users_col.insert_one({
            "user_id": user_id,
            "name": name,
            "api_key": api_key,
            "role": role,
        })
    except DuplicateKeyError:
        return jsonify({"error": "User already registered"}), 422

    return jsonify({"name": name, "role": role, "user-id": user_id, "API-key": api_key}), 201


@app.route("/register", methods=["GET"])
@require_mngr
def list_users(caller_id, role):
    result = [
        {"name": u["name"], "user-id": u["user_id"], "role": u["role"], "API-key": u["api_key"]}
        for u in users_col.find({}, {"_id": 0})
    ]
    return jsonify(result), 200


# ---------------------------------------------------------------------------
# /validate and /validate/{user-id}
# ---------------------------------------------------------------------------

@app.route("/validate", methods=["POST"])
def validate_key():
    """Internal: find the user an API-key belongs to.

    trainer and schedule only receive X-Api-Key, so they need the user-id too.
    """
    data = request.get_json(silent=True)
    if (not isinstance(data, dict)
            or set(data) != {"API-key"}
            or not isinstance(data["API-key"], str)):
        return jsonify({"error": "Bad Request"}), 400

    user = users_col.find_one({"api_key": data["API-key"]})
    if user is None:
        return jsonify({"error": "Unauthorized"}), 401

    return jsonify({"user-id": user["user_id"], "role": user["role"]}), 200


@app.route("/validate/<int:user_id>", methods=["POST"])
def validate(user_id):
    data = request.get_json(silent=True)
    if (not isinstance(data, dict)
            or set(data) != {"API-key"}
            or not isinstance(data["API-key"], str)):
        return jsonify({"error": "Bad Request"}), 400

    user = users_col.find_one({"user_id": user_id})
    if user is None or user["api_key"] != data["API-key"]:
        return jsonify({"error": "Unauthorized"}), 401

    return jsonify({"role": user["role"]}), 200


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
