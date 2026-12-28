import os
from flask import Flask
from pymongo import MongoClient

app = Flask(__name__)

MONGO_HOST = os.getenv("MONGO_HOST", "mongo-registry")
MONGO_PORT = int(os.getenv("MONGO_PORT", 27017))
client = MongoClient(MONGO_HOST, MONGO_PORT)
db = client["register_db"]

# TODO: seed admin, /register, /validate/{user-id}


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
