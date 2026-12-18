import os

import psycopg
from fastapi import FastAPI, Response, status
from redis import Redis
from redis.exceptions import RedisError
from redis.backoff import NoBackoff
from redis.retry import Retry

app = FastAPI(title="Gamestone Accounts")


@app.get("/healthz", responses={503: {"description": "Dependency unavailable"}})
def health(response: Response) -> dict[str, str]:
    """Проверяет SQL-запрос и доступность очереди Redis."""
    try:
        # Адрес и учётные данные берутся из переменных окружения PG*.
        with psycopg.connect(connect_timeout=2, options="-c statement_timeout=2000") as db:
            postgres_ok = db.execute("SELECT 1").fetchone() == (1,)
    except psycopg.Error:
        postgres_ok = False

    try:
        with Redis(
            host=os.environ["REDIS_HOST"],
            socket_connect_timeout=1,
            socket_timeout=1,
            retry=Retry(NoBackoff(), 0),
        ) as queue:
            redis_ok = queue.ping()
    except RedisError:
        redis_ok = False

    if not (postgres_ok and redis_ok):
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "postgres": "ok" if postgres_ok else "error",
        "redis": "ok" if redis_ok else "error",
    }
