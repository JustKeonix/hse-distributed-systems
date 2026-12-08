import logging
import psycopg  # connection settings come from PGHOST, PGUSER, PGPASSWORD, PGDATABASE env vars
from flask import Flask, request

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
app = Flask(__name__)


@app.get("/livez")
def livez():
    return {"status": "ok"}


@app.get("/readyz")
def readyz():
    try:
        with psycopg.connect(connect_timeout=2) as conn:
            conn.execute("SELECT 1")
        return {"status": "ok"}
    except psycopg.Error as e:
        logging.error("Readiness check failed: %s", e)
        return {"status": "not ready"}, 503


@app.post("/")
def increment():
    n = request.get_json(force=True)["number"]

    with psycopg.connect() as conn:
        saved = conn.execute(
            "INSERT INTO processed_numbers (number) VALUES (%s) ON CONFLICT DO NOTHING", (n,)
        ).rowcount
        next_found = conn.execute(
            "SELECT 1 FROM processed_numbers WHERE number = %s", (n + 1,)
        ).fetchone()

        if not saved:  # exception #1
            conn.execute(
                "INSERT INTO error_log (number, error) VALUES (%s, 'ALREADY_RECEIVED')", (n,)
            )
            logging.warning("Rejected number=%s: already received", n)
            return {"error": "number already received"}, 409

        if next_found:  # exception #2
            conn.rollback()  # undo saving n
            conn.execute(
                "INSERT INTO error_log (number, error) VALUES (%s, 'ONE_LESS_THAN_PROCESSED')", (n,)
            )
            logging.warning("Rejected number=%s: one less than processed (%s)", n, n + 1)
            return {"error": "number is one less than a processed number"}, 409

        logging.info("Processed number=%s -> result=%s", n, n + 1)
        return {"result": n + 1}


# Create the two tables on startup (serialized across replicas)
with psycopg.connect() as conn:
    conn.execute("SELECT pg_advisory_xact_lock(1)")
    conn.execute("CREATE TABLE IF NOT EXISTS processed_numbers (number INTEGER PRIMARY KEY)")
    conn.execute("CREATE TABLE IF NOT EXISTS error_log (number INTEGER, error TEXT)")
logging.info("Database tables ready")