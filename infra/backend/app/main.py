import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.controllers import export_controller, gamestone_controller, steam, tasks
from app.db.base_setup import engine
from app.security.encryption_handler import get_cipher


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_cipher()
    yield
    engine.dispose()


app = FastAPI(title="AutoRegistrator Service", version="0.3.0", lifespan=lifespan,
              description="Вход через Steam подтверждает SteamID в браузере. Задачи используют только "
                          "учебные данные @example.test. Их результаты — SIMULATED или IMPORTED.")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=[
    "fastapi_backend", *(host.split(":")[0] for host in steam.ORIGINS),
])
app.include_router(tasks.router)
app.include_router(gamestone_controller.router)
app.include_router(steam.router)
app.include_router(export_controller.router)


@app.exception_handler(RequestValidationError)
async def invalid_request(_: Request, exc: RequestValidationError):
    # FastAPI's default handler can echo raw inputs, including plaintext passwords.
    safe_fields = {"email", "password", "backup_email", "simulate_failure", "task_id", "status",
                   "steam_id", "steam_guard_r_code", "ma_file_url", "limit", "offset"}
    fields = sorted({e["loc"][-1] for e in exc.errors() if e["loc"] and e["loc"][-1] in safe_fields})
    return JSONResponse(status_code=422, content={"detail": "Проверьте тестовые данные", "fields": fields})


@app.middleware("http")
async def response_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith(("/api/", "/gamestone/", "/healthz")):
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.get("/healthz", responses={503: {"description": "Dependency unavailable"}})
def health(response: Response) -> dict[str, str]:
    """Проверяет SQL-запрос и доступность очереди Redis."""
    try:
        with engine.connect() as db:
            postgres_ok = db.scalar(text("SELECT 1")) == 1
    except SQLAlchemyError:
        postgres_ok = False

    try:
        with Redis(
            host=os.environ["REDIS_HOST"],
            port=int(os.environ["REDIS_PORT"]),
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


# Mount only the exported UI, never the project root or backend sources.
if Path("/srv/frontend/index.html").is_file():
    app.mount("/", StaticFiles(directory="/srv/frontend", html=True), name="ui")
