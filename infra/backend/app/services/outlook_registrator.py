import os
from uuid import UUID

from app.models.pairing import Pairing
from app.security.encryption_handler import EncryptionHandler
from app.services.provider_http import ProviderError, request_json


# https://firstmail.ltd/developers/api/ documents authentication, but there
# is no published Outlook creation operation. No URL can be supplied via env.
FIRSTMAIL_HOST = "firstmail.ltd"
OUTLOOK_CREATE_PATH: str | None = None


class OutlookRegistrator:
    """The proposed T7 exchange is only exercised by local contract tests."""

    def __init__(self, enc_handler: EncryptionHandler):
        self.cipher = enc_handler

    @staticmethod
    def _api_headers() -> dict[str, str]:
        username = os.getenv("FIRSTMAIL_USERNAME", "")
        token = os.getenv("FIRSTMAIL_API_KEY", "")
        for value in (username, token):
            if not value or ":" in value or any(not 33 <= ord(char) <= 126 for char in value):
                raise ProviderError("invalid_configuration")
        return {"X-API-KEY": f"{username}:{token}"}

    @classmethod
    def check_configuration(cls) -> str:
        """Local syntax check only. Never display settings or contact the provider."""
        missing = [name for name in ("FIRSTMAIL_USERNAME", "FIRSTMAIL_API_KEY")
                   if not os.getenv(name, "").strip()]
        if missing:
            return "Не заполнены поля " + ", ".join(missing) + "."
        try:
            cls._api_headers()
        except ProviderError:
            return "Проверьте формат логина и токена. Укажите их отдельно, без пробелов и двоеточий."
        return "Логин и токен заданы. Формат заголовка X-API-KEY проверен локально."

    def register_outlook_email(
        self, email: str, backup_email: str | None, *, pairing_id: str
    ) -> dict:
        if OUTLOOK_CREATE_PATH is None:
            raise ProviderError("outlook_creation_unavailable")
        try:
            if (str(UUID(pairing_id)) != pairing_id or not isinstance(email, str)
                    or not email.strip() or (backup_email is not None and not isinstance(backup_email, str))):
                raise ValueError
        except (ValueError, AttributeError, TypeError):
            raise ProviderError("invalid_input") from None
        data = request_json(
            "POST", FIRSTMAIL_HOST, OUTLOOK_CREATE_PATH,
            payload={"email": email, "backup_email": backup_email}, headers=self._api_headers(),
        )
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
    print("Проверка без сети. Действительность токена не проверялась. Создание Outlook отключено.")
