import os
from flask import Flask
from pymongo import MongoClient

app = Flask(__name__)

MONGO_HOST = os.getenv("MONGO_HOST", "mongo-exercises")
MONGO_PORT = int(os.getenv("MONGO_PORT", 27017))
client = MongoClient(MONGO_HOST, MONGO_PORT)
db = client["schedule_db"]

REGISTER_URL = os.getenv("REGISTER_URL", "http://register:8000")
TRAINER_URL = os.getenv("TRAINER_URL", "http://trainer:8000")
API_NINJAS_KEY = os.getenv("API_NINJAS_KEY")

# TODO: /exercises, /exercises/{exercise-code}, /schedule,
#       /schedule/{user-id}/{exercise-code}, /schedule/{user-id}/appts/{appt-id}


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
