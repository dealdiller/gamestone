"""A short-lived, browser-bound SteamID proof, separate from demo Pairings."""

import hashlib
import json
import os
import re
from datetime import UTC, datetime, timedelta
from secrets import compare_digest, token_urlsafe
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from app.security.encryption_handler import get_cipher
from app.services import steam_openid
from app.services.provider_http import ProviderError

PREFIX = "/api/v1/steam"
FLOW_COOKIE = "gs_steam_flow"
SESSION_COOKIE = "gs_steam_session"
FLOW_SECONDS = 600
SESSION_SECONDS = 3600
router = APIRouter(prefix=PREFIX, tags=["Вход через Steam"])
ORIGINS = {f"{host}:8000": f"http://{host}:8000" for host in ("localhost", "127.0.0.1")}

public = os.getenv("GAMESTONE_PUBLIC_ORIGIN", "").strip().rstrip("/")
if public:
    parsed = urlsplit(public)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.netloc != parsed.hostname or public != f"https://{parsed.hostname}"
            or not re.fullmatch(r"[a-zA-Z0-9.-]+", parsed.hostname)):
        raise RuntimeError("GAMESTONE_PUBLIC_ORIGIN must be https://hostname without a port or path")
    ORIGINS[parsed.hostname] = public

store = Redis(
    host=os.environ["REDIS_HOST"], port=int(os.environ["REDIS_PORT"]), db=1,
    decode_responses=True, socket_connect_timeout=2, socket_timeout=2, retry=Retry(NoBackoff(), 0),
)


def _origin(request: Request) -> str:
    origin = ORIGINS.get(request.headers.get("host", ""))
    if not origin:
        raise HTTPException(400, "Откройте панель по настроенному адресу")
    if request.method == "POST" and (
        request.headers.get("origin") != origin or request.headers.get("x-gamestone-action") != "steam"
    ):
        raise HTTPException(403, "Начните действие из панели Gamestone")
    return origin


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _cookie_id(request: Request, name: str) -> str | None:
    value = request.cookies.get(name, "")
    return _digest(value) if re.fullmatch(r"[A-Za-z0-9_-]{43}", value) else None


def _set_cookie(response: Response, origin: str, name: str, value: str, ttl: int) -> None:
    response.set_cookie(name, value, max_age=ttl, path=PREFIX, httponly=True,
                        secure=origin.startswith("https://"), samesite="lax")


def _forget(request: Request, response: Response) -> None:
    for cookie, prefix in ((FLOW_COOKIE, "steam:flow:"), (SESSION_COOKIE, "steam:session:")):
        key = _cookie_id(request, cookie)
        if key:
            store.delete(prefix + key)
            response.delete_cookie(cookie, path=PREFIX)


def _return_to(origin: str, state: str) -> str:
    return f"{origin}{PREFIX}/callback?state={state}"


@router.post("/login")
def login(request: Request, response: Response) -> dict[str, str]:
    """Начать вход владельца. Пароль и коды вводятся только в Steam."""
    origin = _origin(request)
    secret = token_urlsafe(32)
    state = _digest(secret)
    try:
        _forget(request, response)
        store.set("steam:flow:" + state, origin, ex=FLOW_SECONDS)
    except RedisError:
        raise HTTPException(503, "Не удалось начать вход") from None
    _set_cookie(response, origin, FLOW_COOKIE, secret, FLOW_SECONDS)
    return {"url": steam_openid.login_url(origin, _return_to(origin, state))}


@router.get("/callback", include_in_schema=False)
def callback(request: Request) -> RedirectResponse:
    """Only a signed assertion from Steam can issue a session."""
    origin = _origin(request)
    failure = RedirectResponse("/#steam-invalid", status_code=303)
    if len(request.scope["query_string"]) > 8192:
        return failure
    pairs = request.query_params.multi_items()
    fields = dict(pairs)
    state = fields.pop("state", "")
    binding = _cookie_id(request, FLOW_COOKIE)
    if (len(pairs) != len(fields) + 1 or binding is None
            or not re.fullmatch(r"[0-9a-f]{64}", state) or not compare_digest(binding, state)):
        return failure
    try:
        # Consume the request exactly once, even if the browser retries during verification.
        if store.getdel("steam:flow:" + state) != origin:
            return failure
        if fields.get("openid.mode") == "cancel":
            cancelled = RedirectResponse("/#steam-cancelled", status_code=303)
            cancelled.delete_cookie(FLOW_COOKIE, path=PREFIX)
            return cancelled
        steam_id, nonce = steam_openid.verify_assertion(fields, _return_to(origin, state))
        if not store.set("steam:nonce:" + _digest(nonce), "1", nx=True,
                         ex=steam_openid.NONCE_MAX_AGE + steam_openid.CLOCK_SKEW + 1):
            return failure
        session = token_urlsafe(32)
        data = {"steam_id": steam_id, "origin": origin,
                "expires_at": (datetime.now(UTC) + timedelta(seconds=SESSION_SECONDS)).isoformat()}
        key = "steam:session:" + _digest(session)
        store.set(key, get_cipher().encrypt(json.dumps(data), context=key), ex=SESSION_SECONDS)
    except steam_openid.InvalidAssertion:
        return failure
    except (ProviderError, RedisError):
        return RedirectResponse("/#steam-unavailable", status_code=303)
    result = RedirectResponse("/#steam-account", status_code=303)
    result.delete_cookie(FLOW_COOKIE, path=PREFIX)
    _set_cookie(result, origin, SESSION_COOKIE, session, SESSION_SECONDS)
    return result


@router.get("/session")
def current_session(request: Request) -> dict:
    """Steam OpenID подтверждает только SteamID для текущего браузера."""
    origin = _origin(request)
    session_id = _cookie_id(request, SESSION_COOKIE)
    data = {}
    try:
        if session_id:
            key = "steam:session:" + session_id
            raw = store.get(key)
            if raw:
                signed = json.loads(get_cipher().decrypt(raw, context=key))
                if signed["origin"] == origin and datetime.fromisoformat(signed["expires_at"]) > datetime.now(UTC):
                    data = signed
    except RedisError:
        raise HTTPException(503, "Не удалось проверить сеанс") from None
    except (ValueError, KeyError, TypeError):
        # Expired, corrupt or copied sessions must never grant an identity.
        pass
    return {"steam_id": data.get("steam_id"), "expires_at": data.get("expires_at"),
            "guard_status": "UNVERIFIED", "email_verified": False}


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response):
    """Завершить локальный сеанс и отменить незаконченный вход."""
    _origin(request)
    try:
        _forget(request, response)
    except RedisError:
        raise HTTPException(503, "Не удалось закрыть сеанс") from None
