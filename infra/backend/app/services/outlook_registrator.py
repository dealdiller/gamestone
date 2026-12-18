import os
from urllib.parse import urlsplit
from uuid import UUID

from app.models.pairing import Pairing
from app.security.encryption_handler import EncryptionHandler
from app.services.provider_http import ProviderError, request_json


class OutlookRegistrator:
    """One T7 request using the proposed JSON contract. No default provider URL."""

    def __init__(self, enc_handler: EncryptionHandler):
        self.cipher = enc_handler
        self._host, self._path, self._key = self._configuration()

    @staticmethod
    def _configuration() -> tuple[str, str, str]:
        key = os.getenv("FIRSTMAIL_API_KEY", "").strip()
        url = os.getenv("FIRSTMAIL_CREATE_URL", "").strip()
        try:
            target = urlsplit(url)
            if (
                not key or target.scheme != "https" or not target.hostname
                or target.username is not None or target.port not in (None, 443)
                or not target.path.startswith("/") or target.path.startswith("//")
                or target.query or target.fragment
                or any(ord(char) <= 32 or ord(char) >= 127 for char in url)
                or "\\" in url
            ):
                raise ValueError
        except ValueError:
            raise ProviderError("invalid_configuration") from None
        return target.hostname, target.path, key

    @classmethod
    def check_configuration(cls) -> str:
        """Local syntax check only. Never display settings or contact the provider."""
        missing = [name for name in ("FIRSTMAIL_CREATE_URL", "FIRSTMAIL_API_KEY")
                   if not os.getenv(name, "").strip()]
        if missing:
            return "Не заполнены поля " + ", ".join(missing) + "."
        try:
            cls._configuration()
        except ProviderError:
            return "Проверьте формат FIRSTMAIL_CREATE_URL. Нужен HTTPS-адрес без параметров."
        return "Ключ задан, формат URL корректен. Принадлежность адреса и действие ключа не проверялись."

    def register_outlook_email(
        self, email: str, backup_email: str | None, *, pairing_id: str
    ) -> dict:
        try:
            if (str(UUID(pairing_id)) != pairing_id or not isinstance(email, str)
                    or not email.strip() or (backup_email is not None and not isinstance(backup_email, str))):
                raise ValueError
        except (ValueError, AttributeError, TypeError):
            raise ProviderError("invalid_input") from None
        data = request_json("POST", self._host, self._path, payload={
            "email": email, "backup_email": backup_email, "api_key": self._key,
        })
        if data.get("success") is not True:
            raise ProviderError("creation_unconfirmed")
        if data.get("email") != email:
            raise ProviderError("email_mismatch")
        password = data.get("password")
        if not isinstance(password, str) or not password.strip() or len(password) > 1024:
            raise ProviderError("invalid_password")
        try:
            encrypted = self.cipher.encrypt(password, context=f"{pairing_id}:password")
        except UnicodeError:
            raise ProviderError("invalid_password") from None
        return {"success": True, "email": email, "encrypted_password": encrypted}


class SimulatedOutlookRegistrator:
    """Local mailbox simulator. Never sends an address or a secret over HTTP."""

    def __init__(self, enc_handler: EncryptionHandler):
        self.cipher = enc_handler

    def register_outlook_email(self, pairing: Pairing) -> None:
        if pairing.details.get("source") != "simulation" or not pairing.email.endswith("@example.test"):
            raise ValueError("Only synthetic mailboxes are supported")
        # A simulated mailbox uses the original encrypted secret, even on retries.
        self.cipher.decrypt(pairing.password_encrypted, context=f"{pairing.id}:password")


if __name__ == "__main__":
    print(OutlookRegistrator.check_configuration())
    print("Проверка без сети. Ящики не создавались.")
