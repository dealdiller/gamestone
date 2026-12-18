import os
from uuid import UUID

from app.models.pairing import Pairing
from app.security.encryption_handler import EncryptionHandler
from app.services.provider_http import ProviderError, request_json


# https://firstmail.ltd/developers/api/ documents authentication, but there
# is no published Outlook creation operation. The path is overridable via env
# for the first live run, then pin the confirmed value.
FIRSTMAIL_HOST = "firstmail.ltd"
FIRSTMAIL_API_HOST = os.getenv("FIRSTMAIL_API_HOST", "firstmail.ltd")
OUTLOOK_CREATE_PATH: str | None = os.getenv("FIRSTMAIL_CREATE_PATH", "/api/v1/outlook/create")


class OutlookRegistrator:
    """Real Outlook mailbox creation through the Firstmail API."""

    def __init__(self, enc_handler: EncryptionHandler):
        self.cipher = enc_handler

    @staticmethod
    def _api_headers() -> dict[str, str]:
        """X-API-KEY: <username>:<token>, as documented for the Firstmail API."""
        token = os.getenv("FIRSTMAIL_API_KEY", "")
        username = os.getenv("FIRSTMAIL_USERNAME", "")
        if not token or ":" in token or any(not 33 <= ord(char) <= 126 for char in token):
            raise ProviderError("invalid_configuration")
        if not username.strip() or ":" in username or any(not 33 <= ord(char) <= 126 for char in username):
            raise ProviderError("invalid_configuration")
        return {"X-API-KEY": f"{username.strip()}:{token}"}

    @classmethod
    def check_configuration(cls) -> str:
        """Local syntax check only. Never display settings or contact the provider."""
        missing = [name for name in ("FIRSTMAIL_USERNAME", "FIRSTMAIL_API_KEY") if not os.getenv(name, "").strip()]
        if missing:
            return "Не заполнены поля " + ", ".join(missing) + "."
        try:
            cls._api_headers()
        except ProviderError:
            return "Проверьте формат токена. Укажите его без пробелов и двоеточий."
        return "Ключи заданы. Формат заголовка X-API-KEY проверен локально."

    def register_outlook_email(
        self, email: str, backup_email: str | None, *, pairing_id: str
    ) -> dict:
        try:
            if (str(UUID(pairing_id)) != pairing_id or not isinstance(email, str)
                    or not email.strip() or (backup_email is not None and not isinstance(backup_email, str))):
                raise ValueError
        except (ValueError, AttributeError, TypeError):
            raise ProviderError("invalid_input") from None
        data = request_json(
            "POST", FIRSTMAIL_API_HOST, OUTLOOK_CREATE_PATH,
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
    print("Проверка без сети. Действительность ключа не проверялась. Создание Outlook отключено.")
