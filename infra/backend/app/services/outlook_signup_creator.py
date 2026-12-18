import os
import re
from datetime import datetime, timezone

import requests

SIGNUP_PAGE = "https://signup.live.com/signup"
CREATE_ACCOUNT_URL = "https://signup.live.com/API/CreateAccount"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
CAPTCHA_ERRORS = {"1346", "1041", "1040", "1043", "1059"}
USERNAME_ERRORS = {"1184", "1185", "1117", "403", "1204", "1058", "1256", "1242", "1052"}


class SignupError(Exception):
    """Stable codes only. Response bodies may contain secrets."""

    def __init__(self, code: str, *, status: int | None = None):
        super().__init__(code)
        self.code = code
        self.status = status


def _parse_server_data(html: str) -> dict:
    """ServerData is one large JSON literal inside a <script>. The page may
    append more keys after the object, so slice it by brace balance instead
    of relying on what follows the closing brace."""
    marker = re.search(r"var\s+ServerData\s*=\s*\{", html)
    if not marker:
        raise SignupError("signup_page_invalid")
    import json

    depth = 0
    end = -1
    for index in range(marker.end() - 1, len(html)):
        char = html[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                end = index
                break
    if end < 0:
        raise SignupError("signup_page_invalid")
    try:
        data = json.loads(html[marker.end() - 1:end + 1])
    except (json.JSONDecodeError, ValueError):
        raise SignupError("signup_page_invalid") from None
    if not isinstance(data, dict):
        raise SignupError("signup_page_invalid")
    return data


def _unescape_js(value: str) -> str:
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), value)


def _parse_widget(js: str) -> tuple[str, str]:
    token_match = re.search(r'"hipToken":"([^"]+)"', js)
    url_match = re.search(r'"hipChallengeUrl":"([^"]+)"', js)
    if not token_match or not url_match:
        raise SignupError("captcha_widget_invalid")
    hip_token = token_match.group(1)
    image_url = _unescape_js(url_match.group(1))
    return hip_token, image_url


class OutlookSignup:
    """Register an Outlook mailbox through Microsoft's public signup flow."""

    def __init__(self):
        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        })

    def start(self) -> dict:
        """Fetch the signup page, the HIP widget and the captcha image."""
        response = self._session.get(SIGNUP_PAGE, timeout=30)
        if response.status_code != 200:
            raise SignupError(f"http_{response.status_code}", status=response.status_code)
        server_data = _parse_server_data(response.text)
        captcha_info = server_data.get("oCaptchaInfo") or {}
        hip_fid = captcha_info.get("sHipFid") or ""
        widget_url = captcha_info.get("urlHipChallenge") or ""
        challenge_sid = captcha_info.get("sChallengeSid") or ""
        if not (hip_fid and widget_url):
            raise SignupError("captcha_unavailable")
        widget = self._session.get(widget_url, timeout=30)
        if widget.status_code != 200:
            raise SignupError("captcha_widget_unavailable")
        hip_token, image_url = _parse_widget(widget.text)
        image = self._session.get(image_url, timeout=30)
        if image.status_code != 200:
            raise SignupError("captcha_image_unavailable")
        return {
            "uaid": server_data.get("sUnauthSessionID") or "",
            "uiflvr": server_data.get("iUiFlavor"),
            "scid": server_data.get("iScenarioId"),
            "hpgid": server_data.get("hpgid"),
            "site_id": server_data.get("sSiteId") or "",
            "hip_fid": hip_fid,
            "hip_token": hip_token,
            "challenge_sid": challenge_sid,
            "image": image.content,
        }

    def create_account(
        self, *, uaid: str, uiflvr: int | None, scid: int | None, hpgid: int | None,
        site_id: str, hip_fid: str, hip_token: str, challenge_sid: str,
        solution: str, email: str, password: str,
        first_name: str, last_name: str,
        birth_day: int = 15, birth_month: int = 6, birth_year: int = 1990,
        country: str = "US",
    ) -> dict:
        body = {
            "BirthDate": f"{birth_day:02d}:{birth_month:02d}:{birth_year}",
            "Country": country,
            "FirstName": first_name,
            "LastName": last_name,
            "MemberName": email,
            "Password": password,
            "SiteId": site_id,
            "VerificationCode": "",
            "VerificationCodeSlt": "",
            "uiflvr": uiflvr,
            "scid": scid,
            "uaid": uaid,
            "hpgid": hpgid,
            "HFId": hip_fid,
            "HSol": solution,
            "HType": "visual",
            "HId": hip_token,
            "HSId": challenge_sid,
        }
        response = self._session.post(
            CREATE_ACCOUNT_URL,
            json=body,
            headers={"Content-Type": "application/json; charset=utf-8"},
            timeout=30,
        )
        if response.status_code != 200:
            raise SignupError(f"http_{response.status_code}", status=response.status_code)
        try:
            payload = response.json()
        except ValueError:
            raise SignupError("invalid_response") from None
        if not isinstance(payload, dict):
            raise SignupError("invalid_response")
        error = payload.get("error")
        if isinstance(error, dict):
            code = str(error.get("code") or "")
            if code in CAPTCHA_ERRORS:
                raise SignupError("captcha_rejected")
            if code in USERNAME_ERRORS:
                raise SignupError("member_name_taken")
            raise SignupError(f"signup_error_{code}")
        redirect_url = payload.get("redirectUrl")
        if not isinstance(redirect_url, str) or not redirect_url:
            raise SignupError("creation_unconfirmed")
        return {"redirect_url": redirect_url, "slt": payload.get("slt") or ""}


def _split_name(local: str) -> tuple[str, str]:
    parts = re.split(r"[._\-+]", local, maxsplit=1)
    first = parts[0][:32] or "User"
    last = (parts[1] if len(parts) > 1 else parts[0])[:32] or "Account"
    return first.capitalize(), last.capitalize()


def store_captcha_image(pairing_id: str, image: bytes) -> str:
    directory = os.environ.get("CAPTCHA_DIR", "/tmp/gamestone-captcha")
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, pairing_id + ".jpg")
    with open(path, "wb") as handle:
        handle.write(image)
    return path


def cleanup_captcha_image(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass