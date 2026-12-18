from app.models.pairing import Pairing
from app.security.encryption_handler import EncryptionHandler


class TwoFACreator:
    """Verify the synthetic token locally. No Steam Guard service is contacted."""

    def __init__(self, enc_handler: EncryptionHandler):
        self.cipher = enc_handler

    def bind_steam_guard(self, pairing: Pairing) -> None:
        if pairing.steam_id != f"demo-{pairing.id}" or not pairing.steam_guard_r_code_encrypted:
            raise ValueError("Invalid simulation")
        code = self.cipher.decrypt(pairing.steam_guard_r_code_encrypted, context=f"{pairing.id}:guard")
        if not code.startswith("demo-"):
            raise ValueError("Expected a synthetic code")
        pairing.details = {**pairing.details, "binding_status": "SIMULATED"}
