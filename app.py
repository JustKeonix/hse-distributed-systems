import psycopg  # connection settings come from PGHOST, PGUSER, PGPASSWORD env vars
from flask import Flask, request

app = Flask(__name__)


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
            return {"error": "number already received"}, 409

        if next_found:  # exception #2
            conn.rollback()  # undo saving n
            conn.execute(
                "INSERT INTO error_log (number, error) VALUES (%s, 'ONE_LESS_THAN_PROCESSED')", (n,)
            )
            return {"error": "number is one less than a processed number"}, 409

        return {"result": n + 1}


# Create the two tables on startup
with psycopg.connect() as conn:
    conn.execute("CREATE TABLE IF NOT EXISTS processed_numbers (number INTEGER PRIMARY KEY)")
    conn.execute("CREATE TABLE IF NOT EXISTS error_log (number INTEGER, error TEXT)")

app.run(host="0.0.0.0", port=80)
