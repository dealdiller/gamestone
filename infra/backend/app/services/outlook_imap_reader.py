import email
import imaplib
import re
import time

CODE_PATTERN = re.compile(r"(?<!\d)(\d{5})(?!\d)")


class OutlookImapError(Exception):
    """Stable codes only. Mailbox bodies may contain secrets."""

    def __init__(self, code: str, *, status: int | None = None):
        super().__init__(code)
        self.code = code
        self.status = status


IMAP_HOST = "imap.office365.com"
IMAP_PORT = 993


def _fetch_payloads(connection: imaplib.IMAP4_SSL, mailbox: str = "INBOX") -> list[bytes]:
    """Fetch unseen message payloads. Never raises on partial results."""
    connection.select(mailbox, readonly=True)
    result, data = connection.uid("search", None, "UNSEEN")
    if result != "OK":
        raise OutlookImapError("search_failed")
    uids = (data[0] or b"").split()
    payloads: list[bytes] = []
    for uid in uids[-50:]:
        result, part = connection.uid("fetch", uid, "(BODY.PEEK[])")
        if result != "OK":
            continue
        for chunk in part:
            if isinstance(chunk, tuple) and chunk[1]:
                payloads.append(chunk[1])
    return payloads


def _extract_code(payload: bytes) -> str | None:
    try:
        message = email.message_from_bytes(payload)
    except (email.errors.MessageError, UnicodeError):
        return None
    text_parts = []
    if message.get_content_type() == "text/plain":
        text_parts.append(message.get_payload(decode=True) or b"")
    for part in message.walk():
        if part.get_content_type() == "text/plain" and part.get_payload(decode=True):
            text_parts.append(part.get_payload(decode=True))
    blob = b"\n".join(text_parts).decode("utf-8", errors="ignore")
    match = CODE_PATTERN.search(blob)
    return match.group(1) if match else None


def fetch_signup_code(address: str, password: str, *, attempts: int = 20, delay_seconds: float = 3.0) -> str:
    """Wait for the Microsoft verification code delivered to a new mailbox.

    Outlook signup verification goes to SMS or the mailbox itself. The operator
    relays a manual code when neither channel is reachable.
    """
    for attempt in range(attempts):
        try:
            connection = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
        except (OSError, imaplib.IMAP4.error) as exc:
            raise OutlookImapError("imap_connect_failed") from exc
        try:
            connection.login(address, password)
            for payload in _fetch_payloads(connection):
                code = _extract_code(payload)
                if code:
                    return code
        except imaplib.IMAP4.error as exc:
            raise OutlookImapError("imap_login_failed") from exc
        finally:
            try:
                connection.logout()
            except Exception:
                pass
        if attempt < attempts - 1:
            time.sleep(delay_seconds)
    raise OutlookImapError("code_not_found")


__all__ = ["CODE_PATTERN", "OutlookImapError", "fetch_signup_code"]