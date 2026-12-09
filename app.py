import logging
import psycopg  # connection settings come from PGHOST, PGUSER, PGPASSWORD, PGDATABASE env vars
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from psycopg_pool import ConnectionPool, PoolTimeout

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

app = FastAPI()
db_pool = ConnectionPool(min_size=1, max_size=4, timeout=2.0, kwargs={"autocommit": True})


@app.get("/livez")
async def liveness_check():
    return {"status": "ok"}


@app.get("/readyz")
async def readiness_check():
    try:
        db_conn = await psycopg.AsyncConnection.connect(connect_timeout=2, autocommit=True)
        async with db_conn:
            await db_conn.execute("SELECT 1")
        return {"status": "ok"}
    except psycopg.Error as db_error:
        logging.error("Readiness check failed: %s", db_error)
        return JSONResponse({"status": "not ready"}, status_code=503)


@app.post("/")
def increment_number(request_body: dict):
    received_number = request_body["number"]
    next_number = received_number + 1

    try:
        with db_pool.connection() as db_conn:
            was_inserted = (
                    db_conn.execute(
                        """
                        INSERT INTO processed_numbers (number)
                        SELECT %(received_number)s
                            WHERE NOT EXISTS (
                        SELECT * FROM processed_numbers WHERE number = %(next_number)s
                            )
                        ON CONFLICT DO NOTHING
                        """,
                        {"received_number": received_number, "next_number": next_number},
                    ).rowcount
                    == 1
            )

            if was_inserted:
                logging.info("Processed number=%s -> result=%s", received_number, next_number)
                return {"result": next_number}

            already_processed = (
                    db_conn.execute(
                        "SELECT number FROM processed_numbers WHERE number = %(received_number)s",
                        {"received_number": received_number},
                    ).fetchone()
                    is not None
            )

            if already_processed:
                error_code = "ALREADY_RECEIVED"
                error_message = "number already received"
            else:
                error_code = "ONE_LESS_THAN_PROCESSED"
                error_message = "number is one less than a processed number"

            db_conn.execute(
                "INSERT INTO error_log (number, error) VALUES (%(received_number)s, %(error_code)s)",
                {"received_number": received_number, "error_code": error_code},
            )
            logging.warning("Rejected number=%s: %s", received_number, error_message)
            return JSONResponse({"error": error_message}, status_code=409)
    except PoolTimeout:
        logging.warning("Overloaded (DB pool exhausted) for number=%s", received_number)
        return JSONResponse(
            {"error": "server overloaded"},
            status_code=503,
            headers={"Retry-After": "1"},
        )


# Create the two tables on startup (lock ID 1 serializes concurrent replicas)
with db_pool.connection() as db_conn, db_conn.transaction():
    db_conn.execute("SELECT pg_advisory_xact_lock(1)")
    db_conn.execute("CREATE TABLE IF NOT EXISTS processed_numbers (number INTEGER PRIMARY KEY)")
    db_conn.execute("CREATE TABLE IF NOT EXISTS error_log (number INTEGER, error TEXT)")
logging.info("Database tables ready")
