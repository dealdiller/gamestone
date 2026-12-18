"""Steam OpenID 2.0 with direct signature verification and a pinned provider."""

import re
from contextlib import closing
from datetime import UTC, datetime
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlencode

from app.services.provider_http import ProviderError

STEAM_HOST = "steamcommunity.com"
LOGIN_PATH = "/openid/login"
ENDPOINT = f"https://{STEAM_HOST}{LOGIN_PATH}"
NS = "http://specs.openid.net/auth/2.0"
IDENTIFIER = NS + "/identifier_select"
SIGNED = {"op_endpoint", "claimed_id", "identity", "return_to", "response_nonce", "assoc_handle"}
REQUIRED = {"openid." + name for name in SIGNED | {"ns", "mode", "sig", "signed"}}
NONCE_MAX_AGE = 600
CLOCK_SKEW = 60


class InvalidAssertion(ValueError):
    """The callback is not a valid proof of ownership."""


def login_url(origin: str, return_to: str) -> str:
    return ENDPOINT + "?" + urlencode({
        "openid.ns": NS,
        "openid.mode": "checkid_setup",
        "openid.identity": IDENTIFIER,
        "openid.claimed_id": IDENTIFIER,
        "openid.return_to": return_to,
        "openid.realm": origin + "/",
    })


def _verify_with_steam(fields: dict[str, str]) -> None:
    # The browser cannot choose the verification host, path or HTTP method.
    body = urlencode({**fields, "openid.mode": "check_authentication"}).encode("ascii")
    try:
        with closing(HTTPSConnection(STEAM_HOST, timeout=10)) as conn:
            conn.request("POST", LOGIN_PATH, body, {"Content-Type": "application/x-www-form-urlencoded"})
            with conn.getresponse() as response:
                if response.status != 200:
                    raise ProviderError("steam_unavailable")
                length = response.length
                raw = response.read(4097)
                if len(raw) > 4096 or (length is not None and len(raw) != length):
                    raise InvalidAssertion
    except (OSError, HTTPException):
        raise ProviderError("steam_unavailable") from None

    result = {}
    for line in raw.splitlines():
        key, sep, value = line.partition(b":")
        if not sep or key in result or key not in {b"ns", b"is_valid", b"invalidate_handle"}:
            raise InvalidAssertion
        result[key] = value
    if result.get(b"ns") != NS.encode() or result.get(b"is_valid") != b"true":
        raise InvalidAssertion


def verify_assertion(fields: dict[str, str], return_to: str) -> tuple[str, str]:
    if not REQUIRED <= fields.keys() <= REQUIRED | {"openid.invalidate_handle"}:
        raise InvalidAssertion
    if any(not value or not value.isascii() or not value.isprintable() for value in fields.values()):
        raise InvalidAssertion
    if (fields["openid.ns"] != NS or fields["openid.mode"] != "id_res"
            or fields["openid.return_to"] != return_to or fields["openid.op_endpoint"] != ENDPOINT
            or fields["openid.claimed_id"] != fields["openid.identity"]):
        raise InvalidAssertion
    # Both the documented http: identifier and HTTPS identifiers are opaque
    # signed values. Neither is fetched. All verification traffic uses HTTPS.
    match = re.fullmatch(r"https?://steamcommunity\.com/openid/id/([1-9][0-9]{16})", fields["openid.claimed_id"])
    signed = fields["openid.signed"].split(",")
    if (not match or not SIGNED.issubset(signed) or len(set(signed)) != len(signed)
            or any("openid." + name not in fields for name in signed)):
        raise InvalidAssertion
    nonce = fields["openid.response_nonce"]
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z[!-~]{0,235}", nonce):
        raise InvalidAssertion
    try:
        issued = datetime.fromisoformat(nonce[:20])
    except ValueError:
        raise InvalidAssertion from None
    if not -CLOCK_SKEW <= (datetime.now(UTC) - issued).total_seconds() <= NONCE_MAX_AGE:
        raise InvalidAssertion
    _verify_with_steam(fields)
    return match[1], nonce
