from secrets import token_hex

from app.models.pairing import Pairing
from app.security.encryption_handler import EncryptionHandler


class SteamRegistrator:
    """Local simulator. Its IDs and codes are intentionally invalid outside the demo."""

    def __init__(self, enc_handler: EncryptionHandler):
        self.cipher = enc_handler

    def register_steam_account(self, pairing: Pairing) -> None:
        pairing.steam_id = f"demo-{pairing.id}"
        pairing.steam_guard_r_code_encrypted = self.cipher.encrypt(
            "demo-" + token_hex(8), context=f"{pairing.id}:guard"
        )
