import logging
import os
import threading
import urllib3_future as urllib3
from flask import Flask, request
from psycopg_pool import ConnectionPool

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

POD_COUNT = 4
NUMBERS_PER_CHUNK = 1000
CURRENT_POD_ID = int(os.environ["HOSTNAME"].rsplit("-", 1)[-1])

app = Flask(__name__)
peer_http_client = urllib3.PoolManager(
    maxsize=10,
    timeout=60.0,
    disabled_svn={urllib3.HttpVersion.h11},
)
db_pool = ConnectionPool(max_size=16, kwargs={"autocommit": True})
seen_numbers_lock = threading.Lock()

# Create dumb tables (no PRIMARY KEY / constraints) and reload this pod's owned numbers on startup
with db_pool.connection() as db_conn, db_conn.transaction():
    db_conn.execute("SELECT pg_advisory_xact_lock(1)")
    db_conn.execute("CREATE TABLE IF NOT EXISTS processed_numbers (number INTEGER)")
    db_conn.execute("CREATE TABLE IF NOT EXISTS error_log (number INTEGER, error TEXT)")

with db_pool.connection() as db_conn:
    owned_rows = db_conn.execute(
        t"""
        SELECT number FROM processed_numbers
        WHERE (number / {NUMBERS_PER_CHUNK}) % {POD_COUNT} = {CURRENT_POD_ID}
        """
    ).fetchall()
seen_numbers = {row[0] for row in owned_rows}
logging.info("Pod %s ready (%s numbers loaded)", CURRENT_POD_ID, len(seen_numbers))


def owner_pod_id(number: int) -> int:
    return (number // NUMBERS_PER_CHUNK) % POD_COUNT


def peer_pod_url(pod_id: int) -> str:
    return f"http://increment-app-{pod_id}.increment-app:8080"


def is_number_processed(number: int) -> bool:
    target_pod_id = owner_pod_id(number)
    if target_pod_id == CURRENT_POD_ID:
        return number in seen_numbers
    # Boundary case (e.g. 999 -> ask the next pod if it has 1000)
    response = peer_http_client.request("GET", f"{peer_pod_url(target_pod_id)}/has/{number}")
    return response.json()["exists"]


@app.get("/has/<int:number>")
def has_number(number: int):
    return {"exists": number in seen_numbers}


@app.post("/")
def increment_number():
    received_number = request.get_json()["number"]
    target_pod_id = owner_pod_id(received_number)

    if target_pod_id != CURRENT_POD_ID:
        peer_response = peer_http_client.request(
            "POST",
            f"{peer_pod_url(target_pod_id)}/",
            json={"number": received_number},
        )
        return peer_response.json(), peer_response.status

    next_number = received_number + 1

    with seen_numbers_lock:
        if received_number in seen_numbers:
            error_code = "ALREADY_RECEIVED"
            error_message = "number already received"
        elif is_number_processed(next_number):
            error_code = "ONE_LESS_THAN_PROCESSED"
            error_message = "number is one less than a processed number"
        else:
            seen_numbers.add(received_number)
            error_code = None

    if error_code:
        with db_pool.connection() as db_conn:
            db_conn.execute(
                t"INSERT INTO error_log (number, error) VALUES ({received_number}, {error_code})"
            )
        logging.warning("Rejected number=%s: %s", received_number, error_message)
        return {"error": error_message}, 409

    with db_pool.connection() as db_conn:
        db_conn.execute(t"INSERT INTO processed_numbers (number) VALUES ({received_number})")
    return {"result": next_number}
