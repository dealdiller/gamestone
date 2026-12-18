import base64
import os
import unittest

from app.security.encryption_handler import EncryptionHandler


def cipher():
    return EncryptionHandler(base64.b64encode(os.urandom(32)).decode())


class EncryptionTests(unittest.TestCase):
    def test_round_trip(self):
        handler = cipher()
        for value in ("", "a", "a" * 16, "кириллица 🐈" * 100, "ends in \0\0"):
            with self.subTest(size=len(value)):
                token = handler.encrypt(value)
                self.assertEqual(value, handler.decrypt(token))
                self.assertNotEqual(token, handler.encrypt(value))

    def test_tampering_wrong_key_wrong_row_and_wrong_field(self):
        handler = cipher()
        token = handler.encrypt("test", context="id:guard")
        for aad in ("id:password", "other:guard", ""):
            with self.assertRaises(ValueError):
                handler.decrypt(token, context=aad)
        with self.assertRaises(ValueError):
            cipher().decrypt(token, context="id:guard")
        raw = bytearray(base64.b64decode(token[3:]))
        raw[-1] ^= 1
        for broken in ("v1." + base64.b64encode(raw).decode(), token[:-4], "v3." + token[3:], "bad", "v1.=="):
            with self.assertRaises(ValueError):
                handler.decrypt(broken, context="id:guard")

    def test_enforces_256_bit_key(self):
        for key in ("", "invalid", base64.b64encode(os.urandom(16)).decode(), None):
            with self.assertRaises(ValueError):
                EncryptionHandler(key)
