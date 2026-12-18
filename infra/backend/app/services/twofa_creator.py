import re

from app.models.pairing import Pairing, Status
from app.security.encryption_handler import EncryptionHandler


class SimulatedTwoFACreator:
    """Verify the synthetic token locally. No Steam Guard service is contacted."""

    def __init__(self, enc_handler: EncryptionHandler):
        self.cipher = enc_handler

    def bind_steam_guard(self, pairing: Pairing) -> Status:
        if (pairing.details.get("source") != "simulation" or pairing.steam_id != f"demo-{pairing.id}"
                or not pairing.steam_guard_r_code_encrypted):
            raise ValueError("Invalid simulation")
        code = self.cipher.decrypt(pairing.steam_guard_r_code_encrypted, context=f"{pairing.id}:guard")
        if not re.fullmatch(r"demo-[a-f0-9]{16}", code):
            raise ValueError("Expected a synthetic code")
        return Status.SIMULATED
