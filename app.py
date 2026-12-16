import logging
from contextlib import asynccontextmanager
import psycopg  # connection settings come from PGHOST, PGUSER, PGPASSWORD, PGDATABASE env vars
from async_batcher import AsyncBatcher
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from psycopg_pool import AsyncConnectionPool

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

POOL_SIZE = 16  # 4 replicas * 16 = 64 connections (under Postgres default max_connections=100)

ERROR_MESSAGES = {
    "ALREADY_RECEIVED": "number already received",
    "ONE_LESS_THAN_PROCESSED": "number is one less than a processed number",
}

db_pool = AsyncConnectionPool(
    min_size=POOL_SIZE,
    max_size=POOL_SIZE,
    open=False,
    kwargs={"autocommit": True},
)


async def process_batch(numbers: list[int]):
    # Sort ascending by number so concurrent batches lock keys in the same order (no deadlocks).
    # Keep original index so each response maps back to the right HTTP caller.
    indexed_numbers = sorted(enumerate(numbers), key=lambda item: item[1])
    responses = [None] * len(numbers)

    async with db_pool.connection() as db_conn:
        # Pass 1: PG 19 ON CONFLICT DO SELECT + PG 18 RETURNING old handles all 3 outcomes in 1 round trip
        cursors = []
        async with db_conn.pipeline():
            for index, number in indexed_numbers:
                cursor = await db_conn.execute(
                    t"""
                    INSERT INTO processed_numbers (number)
                    SELECT {number}
                    WHERE EXISTS (SELECT 1 FROM processed_numbers WHERE number = {number})
                       OR NOT EXISTS (SELECT 1 FROM processed_numbers WHERE number = {number + 1})
                    ON CONFLICT (number) DO SELECT
                    RETURNING CASE WHEN old.number IS NULL THEN 'OK' ELSE 'ALREADY_RECEIVED' END
                    """
                )
                cursors.append((index, number, cursor))

        rejected = []
        for index, number, cursor in cursors:
            row = await cursor.fetchone()
            outcome = row[0] if row else "ONE_LESS_THAN_PROCESSED"

            if outcome == "OK":
                responses[index] = {"result": number + 1}
                continue

            error_message = ERROR_MESSAGES[outcome]
            rejected.append((number, outcome))
            logging.warning("Rejected number=%s: %s", number, error_message)
            responses[index] = JSONResponse({"error": error_message}, status_code=409)

        # Pass 2: log any rejected numbers in 1 pipelined round trip
        if rejected:
            async with db_conn.pipeline():
                for number, error_code in rejected:
                    await db_conn.execute(
                        t"INSERT INTO error_log (number, error) VALUES ({number}, {error_code})"
                    )

    return responses


batcher = AsyncBatcher.from_callable(
    process_batch, max_batch_size=64, max_queue_time=0.005, concurrency=POOL_SIZE
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await db_pool.open()
    async with db_pool.connection() as db_conn, db_conn.transaction():
        await db_conn.execute("SELECT pg_advisory_xact_lock(1)")
        await db_conn.execute("CREATE TABLE IF NOT EXISTS processed_numbers (number INTEGER PRIMARY KEY)")
        await db_conn.execute("CREATE TABLE IF NOT EXISTS error_log (number INTEGER, error TEXT)")
    logging.info("Database tables ready")
    async with batcher:
        yield
    await db_pool.close()


app = FastAPI(lifespan=lifespan)


@app.get("/livez")
async def liveness_check():
    return {"status": "ok"}


@app.get("/readyz")
async def readiness_check():
    try:
        async with await psycopg.AsyncConnection.connect(connect_timeout=5) as db_conn:
            await db_conn.execute("SELECT 1")
        return {"status": "ok"}
    except psycopg.Error as db_error:
        logging.error("Readiness check failed: %s", db_error)
        return JSONResponse({"status": "not ready"}, status_code=503)


@app.post("/")
async def increment_number(request_body: dict):
    return await batcher.process(request_body["number"])
