from datetime import datetime
import os
from urllib.parse import quote_plus

from flask import Flask, jsonify, request
from pymongo import MongoClient

app = Flask(__name__)


def get_mongo_uri():
    """Build the MongoDB connection URI from environment variables."""
    if os.environ.get("MONGODB_URI"):
        return os.environ["MONGODB_URI"]

    username = os.environ.get("MONGO_USERNAME")
    password = os.environ.get("MONGO_PASSWORD")
    host = os.environ.get("MONGO_HOST", "localhost")
    port = os.environ.get("MONGO_PORT", "27017")

    if username and password:
        user_enc = quote_plus(username)
        pass_enc = quote_plus(password)
        return f"mongodb://{user_enc}:{pass_enc}@{host}:{port}/?authSource=admin"

    return f"mongodb://{host}:{port}/"


client = MongoClient(get_mongo_uri())
db = client.flask_db
collection = db.data


@app.route("/")
def index():
    return f"Welcome to the Flask app! The current time is: {datetime.now()}"


@app.route("/data", methods=["GET", "POST"])
def data():
    if request.method == "POST":
        payload = request.get_json()
        if not payload:
            return jsonify({"error": "Invalid or empty JSON payload"}), 400
        collection.insert_one(payload)
        return jsonify({"status": "Data inserted"}), 201

    documents = list(collection.find({}, {"_id": 0}))
    return jsonify(documents), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
