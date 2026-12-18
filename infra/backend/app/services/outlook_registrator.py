from app.models.pairing import Pairing
from app.security.encryption_handler import EncryptionHandler


class OutlookRegistrator:
    """Local mailbox simulator. Never sends an address or a secret over HTTP."""

    def __init__(self, enc_handler: EncryptionHandler):
        self.cipher = enc_handler

    def register_outlook_email(self, pairing: Pairing) -> None:
        if not pairing.email.endswith("@example.test"):
            raise ValueError("Only synthetic mailboxes are supported")
        # A simulated mailbox uses the original encrypted secret, even on retries.
        self.cipher.decrypt(pairing.password_encrypted, context=f"{pairing.id}:password")
