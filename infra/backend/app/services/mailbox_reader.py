import os
import re
from dataclasses import dataclass

from app.services.live_http import LiveProviderError, LiveSession

CODE_PATTERN = re.compile(r"(?<!\d)(\d{5})(?!\d)")


class MailboxError(Exception):
    """Stable codes only. Message bodies may contain secrets."""

    def __init__(self, code: str, *, status: int | None = None):
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class MailMessage:
    subject: str
    body: str


def _config() -> tuple[str, str]:
    token = os.getenv("FIRSTMAIL_API_KEY", "")
    username = os.getenv("FIRSTMAIL_USERNAME", "")
    if not token or ":" in token or any(not 33 <= ord(char) <= 126 for char in token):
        raise MailboxError("invalid_configuration")
    if not username.strip() or ":" in username or any(not 33 <= ord(char) <= 126 for char in username):
        raise MailboxError("invalid_configuration")
    host = os.getenv("FIRSTMAIL_API_HOST", "firstmail.ltd")
    if not re.fullmatch(r"[a-z0-9.-]+", host):
        raise MailboxError("invalid_configuration")
    return host, username.strip() + ":" + token


def _session() -> LiveSession:
    host, api_key = _config()
    return LiveSession(f"https://{host}", headers={"X-API-KEY": api_key})


def list_messages(session: LiveSession, mailbox: str, *, limit: int = 20) -> list[MailMessage]:
    data = session.request("GET", "/api/v1/messages", params={"mailbox": mailbox, "limit": limit})
    items = data.get("messages", data.get("data", data.get("items")))
    if not isinstance(items, list):
        raise MailboxError("invalid_response")
    result = []
    for item in items:
        if not isinstance(item, dict):
            raise MailboxError("invalid_response")
        subject = item.get("subject", item.get("title", ""))
        body = item.get("body", item.get("text", item.get("content", "")))
        if not isinstance(subject, str) or not isinstance(body, str):
            raise MailboxError("invalid_response")
        result.append(MailMessage(subject=subject, body=body))
    return result


def fetch_verification_code(
    mailbox: str, *, attempts: int = 10, delay_seconds: float = 6.0,
    session: LiveSession | None = None,
) -> str:
    """Read the newest Steam confirmation code from the mailbox."""
    import time

    live = session or _session()
    for attempt in range(attempts):
        for message in list_messages(live, mailbox):
            match = CODE_PATTERN.search(message.subject + "\n" + message.body)
            if match:
                return match.group(1)
        if attempt < attempts - 1:
            time.sleep(delay_seconds)
    raise MailboxError("code_not_found")


def fetch_recovery_code(
    mailbox: str, *, attempts: int = 8, delay_seconds: float = 5.0,
    session: LiveSession | None = None,
) -> str:
    """Read the Steam 2FA email verification code from the mailbox."""
    import time

    live = session or _session()
    for attempt in range(attempts):
        for message in list_messages(live, mailbox):
            match = CODE_PATTERN.search(message.subject + "\n" + message.body)
            if match:
                return match.group(1)
        if attempt < attempts - 1:
            time.sleep(delay_seconds)
    raise MailboxError("recovery_code_not_found")


def attach_backup(session: LiveSession, mailbox: str, backup_email: str) -> None:
    """Attach a recovery mailbox so the account stays recoverable."""
    data = session.request("POST", "/api/v1/mailboxes/backup",
                           json_body={"mailbox": mailbox, "backup_email": backup_email})
    if data.get("success") is not True:
        raise MailboxError("backup_unconfirmed")


__all__ = [
    "CODE_PATTERN",
    "MailboxError",
    "MailMessage",
    "attach_backup",
    "fetch_recovery_code",
    "fetch_verification_code",
    "list_messages",
]