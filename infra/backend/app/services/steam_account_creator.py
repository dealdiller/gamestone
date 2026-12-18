import re
import time
from urllib.parse import quote

from app.services.live_http import LiveProviderError, LiveSession

STEAM_BASE = "https://api.steampowered.com"
STEAM_COM = "https://steamcommunity.com"
LOGIN_NAME_PATTERN = re.compile(r"[A-Za-z0-9_]{3,16}")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SteamRegError(Exception):
    """Stable codes only. Response bodies may contain secrets."""

    def __init__(self, code: str, *, status: int | None = None):
        super().__init__(code)
        self.code = code
        self.status = status


class SteamRegistrator:
    """Create an account through Steam's public registration flow."""

    def __init__(self):
        self._session = LiveSession(STEAM_BASE)
        self._community = LiveSession(STEAM_COM)

    @staticmethod
    def _validate(email: str, password: str, account_name: str) -> None:
        if not EMAIL_PATTERN.fullmatch(email):
            raise SteamRegError("invalid_email")
        if len(password) < 8 or len(password) > 64:
            raise SteamRegError("invalid_password")
        if not LOGIN_NAME_PATTERN.fullmatch(account_name):
            raise SteamRegError("invalid_account_name")

    def _fetch_form(self) -> dict:
        data = self._community.request("GET", "/login/find-account/?skip_if_valid=1&applycaptcha=1&formstype=1")
        form = data.get("response") if isinstance(data, dict) else None
        if not isinstance(form, dict) or not form.get("sessionid") or not form.get("loginkey"):
            raise SteamRegError("invalid_form")
        return form

    def create_account(self, email: str, password: str, account_name: str) -> str:
        self._validate(email, password, account_name)
        form = self._fetch_form()
        payload = {
            "accountname": account_name,
            "email": email,
            "password": password,
            "captchagid": "-1",
            "captcha_text": "",
            "month": "01",
            "day": "01",
            "year": "1990",
            "country": "RU",
            "donotredirect": "1",
            "emailauth": "",
            "emailsteamid": "",
            "sessionid": form.get("sessionid", ""),
            "loginkey": form.get("loginkey", ""),
        }
        response = self._community.request("POST", "/login/createaccount/", data=payload)
        response = response.get("response", response)
        if isinstance(response, dict) and response.get("needmailverification"):
            return "verification_sent"
        if isinstance(response, dict) and response.get("requirecaptcha"):
            raise SteamRegError("captcha_required")
        if isinstance(response, dict) and (response.get("needemailvalidation") or response.get("ok")):
            return "verification_sent"
        raise SteamRegError("creation_unconfirmed")

    def confirm_email_verification(self, email: str, password: str, code: str) -> None:
        """Confirm the mailbox with the code Steam sends after registration."""
        if not re.fullmatch(r"\d{5}", code):
            raise SteamRegError("invalid_code")
        response = self._community.request(
            "POST", "/login/verifyemail/",
            data={"emailauth": code, "emailsteamid": "", "donotredirect": "1"},
        )
        response = response.get("response", response)
        if isinstance(response, dict) and (response.get("ok") or response.get("success")):
            return
        raise SteamRegError("verification_unconfirmed")

    def login(self, account_name: str, password: str) -> dict:
        """Log in and return the session cookies and SteamID."""
        response = self._community.request(
            "POST", "/login/",
            data={"username": account_name, "password": password, "rememberlogin": "on"},
        )
        cookies = response.get("cookies") if isinstance(response, dict) else None
        if not isinstance(cookies, dict) or not cookies.get("steamLoginSecure"):
            raise SteamRegError("login_unconfirmed")
        steam_id = cookies.get("steamid") or response.get("steamid")
        if not isinstance(steam_id, str) or not re.fullmatch(r"[1-9][0-9]{16}", steam_id):
            raise SteamRegError("invalid_steam_id")
        return {"steam_id": steam_id, "steam_login_secure": cookies["steamLoginSecure"]}


def make_account_name(email: str) -> str:
    local = email.split("@", 1)[0]
    letters = re.sub(r"[^A-Za-z0-9_]", "", local)
    if len(letters) < 3:
        letters = letters + "steam" + re.sub(r"[^0-9]", "", local)[:2]
    return letters[:16]


def wait_for_code(session: LiveSession, mailbox: str, *, attempts: int = 12, delay_seconds: float = 5.0) -> str:
    """Poll the mailbox for the newest five-digit code. Kept separate for tests."""
    from app.services.mailbox_reader import CODE_PATTERN, list_messages

    for attempt in range(attempts):
        for message in list_messages(session, mailbox):
            match = CODE_PATTERN.search(message.subject + "\n" + message.body)
            if match:
                return match.group(1)
        if attempt < attempts - 1:
            time.sleep(delay_seconds)
    raise SteamRegError("code_not_found")


__all__ = ["SteamRegError", "SteamRegistrator", "make_account_name", "wait_for_code"]