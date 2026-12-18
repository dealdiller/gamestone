import base64
import binascii
import os
from functools import lru_cache

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class EncryptionHandler:
    """Versioned AES-256-GCM. Bind each stored value to its row and column."""

    def __init__(self, secret_key: str):
        try:
            key = base64.b64decode(secret_key, validate=True)
            if len(key) != 32:
                raise ValueError
        except (TypeError, ValueError, binascii.Error):
            raise ValueError("SECRET_CIPHER_KEY must be 32 random bytes in Base64") from None
        self._aes = AESGCM(key)

    def encrypt(self, plaintext: str, *, context: str = "") -> str:
        nonce = os.urandom(12)
        sealed = self._aes.encrypt(nonce, plaintext.encode(), context.encode())
        return "v1." + base64.b64encode(nonce + sealed).decode("ascii")

    def decrypt(self, base64_ciphertext: str, *, context: str = "") -> str:
        try:
            version, data = base64_ciphertext.split(".", 1)
            raw = base64.b64decode(data, validate=True)
            if version != "v1" or len(raw) < 28 or base64.b64encode(raw).decode() != data:
                raise ValueError
            return self._aes.decrypt(raw[:12], raw[12:], context.encode()).decode()
        except (ValueError, InvalidTag, binascii.Error):
            raise ValueError("Invalid encrypted value") from None


@lru_cache
def get_cipher() -> EncryptionHandler:
    return EncryptionHandler(os.environ["SECRET_CIPHER_KEY"])
