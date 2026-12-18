import logging
import os
import secrets

from app.models.pairing import Pairing, Status
from app.security.encryption_handler import EncryptionHandler
from app.services.live_http import LiveProviderError
from app.services.mailbox_reader import (
    MailboxError,
    attach_backup,
    fetch_verification_code,
    _session as mailbox_session,
)
from app.services.outlook_registrator import OutlookRegistrator
from app.services.outlook_signup_creator import (
    SignupError,
    OutlookSignup,
    cleanup_captcha_image,
    store_captcha_image,
)
from app.services.steam_account_creator import SteamRegError, SteamRegistrator, make_account_name
from app.services.steam_guard_creator import GuardBindError, SteamGuardBinder, build_ma_file

logger = logging.getLogger(__name__)

FAILED_BY_STEP = {
    Status.EMAIL: Status.FAILED_EMAIL,
    Status.CAPTCHA: Status.FAILED_EMAIL,
    Status.STEAM: Status.FAILED_STEAM,
    Status.GUARD: Status.FAILED_GUARD,
}


class UnconfirmedBinding(Exception):
    pass


class LiveWorkflowOrchestrator:
    """Real Outlook → Steam → Steam Guard cycle. Runs inside the Celery worker.

    Each step runs in its own transaction. A failure marks the row FAILED_*,
    so a redelivery never repeats a completed step.
    """

    @staticmethod
    def enabled() -> bool:
        """Live registration is off unless explicitly requested."""
        return os.getenv("LIVE_REGISTRATION", "").strip().lower() in ("1", "true", "yes", "on")

    def __init__(self, db, cipher: EncryptionHandler):
        self.db = db
        self.cipher = cipher
        self.mailbox = mailbox_session()
        self.steam = SteamRegistrator()
        self.guard = SteamGuardBinder()
        self.outlook = OutlookRegistrator(cipher)

    def run_full_cycle(self, pairing_id: str, attempt: int) -> None:
        while True:
            with self.db.begin():
                item = self.db.get(Pairing, pairing_id, with_for_update=True, populate_existing=True)
                if item is None or item.attempt != attempt or item.source != "live":
                    return
                if item.status == Status.NEW:
                    item.record(Status.EMAIL)
                    step = Status.EMAIL
                elif item.status in (Status.EMAIL, Status.STEAM, Status.GUARD, Status.CAPTCHA):
                    step = item.status
                else:
                    return

            try:
                if step == Status.EMAIL:
                    self._create_mailbox(item)
                elif step == Status.CAPTCHA:
                    self._solve_captcha(item)
                elif step == Status.STEAM:
                    self._register_steam(item)
                else:
                    self._bind_guard(item)
            except (LiveProviderError, MailboxError, SteamRegError, GuardBindError,
                    SignupError, UnconfirmedBinding, ValueError, TypeError) as exc:
                logger.error("Live cycle %s failed at %s: %s", pairing_id, step, type(exc).__name__)
                self._mark_failed(pairing_id, FAILED_BY_STEP[step])
                return

            with self.db.begin():
                current = self.db.get(Pairing, pairing_id, with_for_update=True, populate_existing=True)
                if current is None or current.status != step:
                    return
                if step == Status.GUARD:
                    current.details = {**current.details, "binding_status": "LIVE"}
                if step == Status.EMAIL and current.status == Status.CAPTCHA:
                    # _create_mailbox re-entered WAITING_CAPTCHA itself; the
                    # next loop iteration handles it as its own step.
                    continue
                current.record({Status.EMAIL: Status.STEAM, Status.STEAM: Status.GUARD,
                                Status.GUARD: Status.SIMULATED, Status.CAPTCHA: Status.STEAM}[step])

    def _mark_failed(self, pairing_id: str, failed: Status) -> None:
        with self.db.begin():
            current = self.db.get(Pairing, pairing_id, with_for_update=True, populate_existing=True)
            if current is not None and current.status in (Status.NEW, Status.EMAIL, Status.STEAM,
                                                          Status.GUARD, Status.CAPTCHA):
                current.record(failed, reason="live")

    def _create_mailbox(self, item: Pairing) -> None:
        if self._use_signup():
            self._create_mailbox_via_signup(item)
            return
        self.outlook.register_outlook_email(item.email, item.backup_email, pairing_id=item.id)
        if item.backup_email:
            try:
                attach_backup(self.mailbox, item.email, item.backup_email)
            except MailboxError as exc:
                logger.warning("Backup attachment unconfirmed for %s: %s", item.id, exc.code)

    @staticmethod
    def _use_signup() -> bool:
        """Microsoft signup replaces the Firstmail panel when explicitly enabled."""
        value = os.getenv("OUTLOOK_REGISTRAR", "").strip().lower()
        return value in ("ms", "microsoft", "signup", "1", "true", "yes", "on")

    def _create_mailbox_via_signup(self, item: Pairing) -> None:
        """Register the mailbox through Microsoft signup, pausing for a human captcha."""
        signup = OutlookSignup()
        page = signup.start()
        local = item.email.split("@", 1)[0]
        first, last = local.split(".", 1) if "." in local else (local, local)
        path = store_captcha_image(item.id, page["image"])
        with self.db.begin():
            current = self.db.get(Pairing, item.id, with_for_update=True, populate_existing=True)
            if current is None or current.status != Status.EMAIL:
                cleanup_captcha_image(path)
                return
            current.details = {
                **current.details,
                "captcha": {
                    "status": "WAITING",
                    "image": path,
                    "uaid": page["uaid"],
                    "uiflvr": page["uiflvr"],
                    "scid": page["scid"],
                    "hpgid": page["hpgid"],
                    "site_id": page["site_id"],
                    "hip_fid": page["hip_fid"],
                    "hip_token": page["hip_token"],
                    "challenge_sid": page["challenge_sid"],
                    "email": current.email,
                    "first_name": first.capitalize() or "User",
                    "last_name": last.capitalize() or "Account",
                    "issued_at": page["uaid"] + secrets.token_urlsafe(8),
                },
            }
            current.record(Status.CAPTCHA)
        logger.info("Live cycle %s waiting for captcha", item.id)

    def _solve_captcha(self, item: Pairing) -> None:
        captcha = item.captcha
        solution = captcha.get("solution")
        if not isinstance(solution, str) or not solution.strip():
            raise UnconfirmedBinding
        image_path = captcha.get("image", "")
        signup = OutlookSignup()
        password = self.cipher.decrypt(item.password_encrypted, context=f"{item.id}:password")
        try:
            signup.create_account(
                uaid=captcha["uaid"], uiflvr=captcha["uiflvr"], scid=captcha["scid"],
                hpgid=captcha["hpgid"], site_id=captcha["site_id"], hip_fid=captcha["hip_fid"],
                hip_token=captcha["hip_token"], challenge_sid=captcha["challenge_sid"],
                solution=solution.strip(), email=captcha["email"], password=password,
                first_name=captcha["first_name"], last_name=captcha["last_name"],
            )
        except SignupError as exc:
            if exc.code == "captcha_rejected":
                self._reissue_captcha(item, signup)
                return
            raise
        finally:
            if isinstance(image_path, str):
                cleanup_captcha_image(image_path)
        with self.db.begin():
            current = self.db.get(Pairing, item.id, with_for_update=True, populate_existing=True)
            if current is not None and current.status == Status.CAPTCHA:
                # The captcha image is consumed. A re-run of the task must
                # start a fresh signup session.
                current.details = {
                    **current.details,
                    "captcha": {**captcha, "status": "SOLVED", "image": ""},
                }

    def _reissue_captcha(self, item: Pairing, signup: OutlookSignup) -> None:
        page = signup.start()
        path = store_captcha_image(item.id, page["image"])
        with self.db.begin():
            current = self.db.get(Pairing, item.id, with_for_update=True, populate_existing=True)
            if current is None or current.status != Status.CAPTCHA:
                cleanup_captcha_image(path)
                return
            captcha = current.captcha
            current.details = {
                **current.details,
                "captcha": {
                    **captcha,
                    "status": "WAITING",
                    "image": path,
                    "uaid": page["uaid"],
                    "uiflvr": page["uiflvr"],
                    "scid": page["scid"],
                    "hpgid": page["hpgid"],
                    "site_id": page["site_id"],
                    "hip_fid": page["hip_fid"],
                    "hip_token": page["hip_token"],
                    "challenge_sid": page["challenge_sid"],
                    "issued_at": page["uaid"] + secrets.token_urlsafe(8),
                },
            }

    def _register_steam(self, item: Pairing) -> None:
        password = self.cipher.decrypt(item.password_encrypted, context=f"{item.id}:password")
        account_name = make_account_name(item.email)
        self.steam.create_account(item.email, password, account_name)
        code = fetch_verification_code(item.email, session=self.mailbox)
        self.steam.confirm_email_verification(item.email, password, code)
        session = self.steam.login(account_name, password)
        with self.db.begin():
            current = self.db.get(Pairing, item.id, with_for_update=True, populate_existing=True)
            if current is None:
                return
            current.steam_id = session["steam_id"]
            current.details = {
                **current.details,
                "steam_account": {"name": account_name},
                "steam_session": {"steam_id": session["steam_id"], "cookies": session["steam_login_secure"]},
            }

    def _bind_guard(self, item: Pairing) -> None:
        session = item.details.get("steam_session", {})
        cookies = session.get("cookies")
        steam_id = session.get("steam_id") or item.steam_id
        if not (isinstance(cookies, str) and isinstance(steam_id, str)):
            raise UnconfirmedBinding

        self.guard.request_email_code(cookies)
        code = fetch_verification_code(item.email, session=self.mailbox, attempts=8)
        result = self.guard.add_authenticator(cookies, steam_id, email_code=code)

        r_code = result["r_code"]
        with self.db.begin():
            current = self.db.get(Pairing, item.id, with_for_update=True, populate_existing=True)
            if current is None:
                return
            current.steam_guard_r_code_encrypted = self.cipher.encrypt(r_code, context=f"{item.id}:guard")
            current.ma_file_url = "file://maFile/" + item.id
            current.details = {
                **current.details,
                "ma_file": build_ma_file(r_code=r_code, ma_file=result["ma_file"]),
                "binding_status": "LIVE",
            }