import base64
import hashlib
import hmac
import json
import os
import struct
import time
from urllib.parse import quote

from app.services.live_http import LiveProviderError, LiveSession

STEAMCOMMUNITY = "https://steamcommunity.com"
STEAM_API = "https://api.steampowered.com"


class GuardBindError(Exception):
    """Stable codes only."""

    def __init__(self, code: str, *, status: int | None = None):
        super().__init__(code)
        self.code = code
        self.status = status


def generate_code(shared_secret: str, *, at: float | None = None) -> str:
    """Steam Guard mobile authenticator code for the current 30-second window."""
    key = base64.b64decode(shared_secret)
    timestamp = int((time.time() if at is None else at) // 30)
    digest = hmac.new(key, struct.pack(">Q", timestamp), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % 100000).zfill(5)


class SteamGuardBinder:
    """Attach the mobile authenticator to a logged-in Steam account."""

    def __init__(self):
        self._community = LiveSession(STEAMCOMMUNITY)
        self._api = LiveSession(STEAM_API)

    def _request_add_confirm(self, session_cookies: str) -> dict:
        """Ask Steam to send the email verification code for the new authenticator."""
        response = self._community.request(
            "POST", "/mobileconfirm/",
            params={"action": "AddAuthenticator"},
            data={"emailauth": "", "donotredirect": "1"},
            headers={"Cookie": session_cookies},
        )
        response = response.get("response", response)
        if isinstance(response, dict) and (response.get("needemailauth") or response.get("success") == 1):
            return {"need_email_code": True}
        if isinstance(response, dict) and (response.get("ok") or response.get("success") == 1):
            return {"need_email_code": False}
        raise GuardBindError("email_confirm_unconfirmed")

    def add_authenticator(
        self, session_cookies: str, steam_id: str, *,
        email_code: str, device_id: str = "android-" + "0" * 16,
    ) -> dict:
        """Complete the email verification and bind the authenticator."""
        if len(email_code) != 5 or not email_code.isdigit():
            raise GuardBindError("invalid_email_code")
        response = self._community.request(
            "POST", "/mobileconfirm/",
            params={"action": "AddAuthenticator"},
            data={"emailauth": email_code, "donotredirect": "1"},
            headers={"Cookie": session_cookies},
        )
        response = response.get("response", response)
        if not isinstance(response, dict) or not (response.get("ok") or response.get("success") == 1):
            raise GuardBindError("email_code_rejected")

        data = self._community.request(
            "GET", "/mobilelogin/getdatarecovery/?steamid=" + steam_id,
            headers={"Cookie": session_cookies},
        )
        payload = data.get("response", data)
        revocation = payload.get("revocation_code")
        identity = payload.get("identity_secret")
        shared = payload.get("shared_secret")
        if not (isinstance(revocation, str) and isinstance(identity, str) and isinstance(shared, str)):
            raise GuardBindError("invalid_secret_response")

        # Finalize the authenticator on the API side.
        final = self._api.request(
            "POST", "/IDeviceAuthorization/AuthorizeDevice/v1?",
            data={"steamid": steam_id, "auth_code": "", "identity_secret": identity},
            headers={"Cookie": session_cookies},
        )
        final_response = final.get("response", final)
        if not isinstance(final_response, dict) or final_response.get("success") != 1:
            raise GuardBindError("authorization_unconfirmed")

        code = generate_code(shared)
        ma_file = {
            "shared_secret": shared,
            "identity_secret": identity,
            "secret_id": payload.get("secret_id", 1),
            "device_id": device_id,
            "revocation_code": revocation,
            "account_name": payload.get("account_name", ""),
            "uri": payload.get("uri", "com.valvesoftware.android.steam.community/"),
            "SteamId": int(steam_id),
            "session": {},
            "enrollment_id": payload.get("enrollment_id", ""),
        }
        return {"r_code": code, "ma_file": ma_file}

    def request_email_code(self, session_cookies: str) -> None:
        """Trigger the email code for the mobile authenticator."""
        self._request_add_confirm(session_cookies)


def build_ma_file(*, r_code: str, ma_file: dict) -> str:
    """Serialize the maFile the way Steam Desktop Authenticator stores it."""
    payload = dict(ma_file)
    payload["session"] = {}
    payload["code"] = r_code
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


__all__ = ["GuardBindError", "SteamGuardBinder", "build_ma_file", "generate_code"]