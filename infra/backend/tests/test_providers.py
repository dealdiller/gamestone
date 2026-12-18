import base64
import json
import os
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

from app.security.encryption_handler import EncryptionHandler
from app.services.outlook_registrator import OutlookRegistrator
from app.services.provider_http import ProviderError
from app.services.steam_registrator import main as steam_main, resolve_steam_id

TEST_PATH = "/test-only/outlook"
CREATE_PATH = "app.services.outlook_registrator.OUTLOOK_CREATE_PATH"
API_HOST = "app.services.outlook_registrator.FIRSTMAIL_API_HOST"
CONNECTION = "app.services.provider_http._connect"


class ProviderHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.received.append((self.path, self.headers.get_content_type(), self.headers.get("X-API-KEY"),
                                     json.loads(body)))
        self.reply()

    def do_GET(self):
        self.server.received.append((self.path, self.headers.get("X-WebAPI-Key")))
        self.reply()

    def reply(self):
        self.send_response(self.server.status)
        self.send_header("Content-Type", self.server.content_type)
        self.send_header("Content-Length", str(len(self.server.body) + self.server.extra_length))
        if self.server.status == 307:
            self.send_header("Location", "/unexpected")
        self.end_headers()
        self.wfile.write(self.server.body)


class ProviderTests(unittest.TestCase):
    """Exercise the full HTTP exchange over loopback with synthetic data."""

    def setUp(self):
        self.cipher = EncryptionHandler(base64.b64encode(os.urandom(32)).decode())
        self.row = str(uuid4())
        self.key = "test-only-key"
        self.username = "TestName"
        self.email, self.backup = "inbox@example.test", "reserve@example.test"
        self.password = "Тестовый-пароль-" + uuid4().hex
        self.success = {"success": True, "email": self.email, "password": self.password}
        self.enterContext(patch.dict(os.environ, FIRSTMAIL_API_KEY=self.key, FIRSTMAIL_USERNAME=self.username))

    def start_server(self, expected_host="firstmail.ltd"):
        server = self.enterContext(HTTPServer(("127.0.0.1", 0), ProviderHandler))
        server.received, server.status, server.extra_length = [], 201, 0
        server.content_type = "application/json; charset=utf-8"
        server.body = json.dumps(self.success).encode()
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        def loopback(host, *, timeout):
            self.assertEqual(host, expected_host)
            self.assertEqual(timeout, 20)
            return HTTPConnection(*server.server_address, timeout=timeout)

        self.enterContext(patch(CONNECTION, side_effect=loopback))
        if expected_host == "firstmail.ltd":
            # Only supply a mock operation after pinning the transport to loopback.
            self.enterContext(patch(CREATE_PATH, TEST_PATH))
            self.enterContext(patch(API_HOST, "firstmail.ltd"))
        return server

    def create(self):
        return OutlookRegistrator(self.cipher).register_outlook_email(
            self.email, self.backup, pairing_id=self.row
        )

    def test_local_configuration_check_never_discloses_credentials_or_connects(self):
        with patch(CONNECTION) as connect:
            check = OutlookRegistrator.check_configuration
            self.assertIn("X-API-KEY", check())
            self.assertNotIn(self.username, check())
            self.assertNotIn(self.key, check())
            with patch.dict(os.environ, FIRSTMAIL_API_KEY=self.username + ":" + self.key):
                self.assertIn("Проверьте формат", check())
                self.assertNotIn(self.key, check())
                self.assertNotIn(self.username, check())
            with patch.dict(os.environ, FIRSTMAIL_API_KEY=""):
                self.assertIn("FIRSTMAIL_API_KEY", check())
            with patch.dict(os.environ, FIRSTMAIL_USERNAME=""):
                self.assertIn("FIRSTMAIL_USERNAME", check())
            connect.assert_not_called()

    def test_creation_path_comes_from_the_module_constant(self):
        with patch(CONNECTION) as connect:
            server = self.start_server()
            result = self.create()
            self.assertEqual(server.received[0][0], TEST_PATH)
            self.assertEqual(result["success"], True)

    def test_post_and_row_bound_encryption(self):
        server = self.start_server()
        result = self.create()
        self.assertEqual(server.received, [(TEST_PATH, "application/json", f"{self.username}:{self.key}", {
            "email": self.email, "backup_email": self.backup,
        })])
        self.assertEqual(set(result), {"email", "success", "encrypted_password"})
        self.assertEqual(result["email"], self.email)
        self.assertIs(result["success"], True)
        self.assertNotIn(self.key, repr(result))
        self.assertNotIn(self.password, repr(result))
        encrypted = result["encrypted_password"]
        self.assertEqual(self.cipher.decrypt(encrypted, context=self.row + ":password"), self.password)
        with self.assertRaises(ValueError):
            self.cipher.decrypt(encrypted, context="different:password")

    def test_reject_missing_or_unsafe_configuration_before_connecting(self):
        with patch(CONNECTION) as connect, patch(CREATE_PATH, TEST_PATH):
            base = dict(os.environ)
            for field in ("FIRSTMAIL_USERNAME", "FIRSTMAIL_API_KEY"):
                for value in ("", " ", "user:token", "new\r\nX-Test: value", "tab\t", "in valid", "bad\x7f"):
                    env = {**base, field: value}
                    # Replace the whole environment so the untouched field is
                    # overridden instead of merged by patch.dict.
                    with self.subTest(field=field), patch.dict(os.environ, env, clear=True):
                        with self.assertRaisesRegex(ProviderError, "^invalid_configuration$"):
                            self.create()
            with self.assertRaisesRegex(ProviderError, "^invalid_input$"):
                OutlookRegistrator(self.cipher).register_outlook_email(self.email, None, pairing_id="bad")
            connect.assert_not_called()

    def test_http_failure_or_redirect_is_never_replayed(self):
        server = self.start_server()
        for status in (307, 401, 429, 503):
            server.status = status
            server.received.clear()
            server.body = (self.key + self.password).encode()
            with self.subTest(status=status), self.assertRaisesRegex(ProviderError, f"^http_{status}$"):
                self.create()
            self.assertEqual(len(server.received), 1)

    def test_unconfirmed_or_invalid_responses(self):
        server = self.start_server()
        for data in (None, [], {}, {"success": True, "email": self.email},
                     {**self.success, "success": False}, {**self.success, "success": "true"},
                     {**self.success, "email": self.backup}, {**self.success, "password": None},
                     {**self.success, "password": ""}, {**self.success, "password": ["bad"]}):
            server.body = json.dumps(data).encode()
            with self.assertRaises(ProviderError) as exc:
                self.create()
            self.assertNotIn(self.password, str(exc.exception))
        for body in (b"{" + self.key.encode(), b"\xff", b"x" * 65537):
            server.body = body
            with self.assertRaises(ProviderError) as exc:
                self.create()
            self.assertNotIn(self.key, str(exc.exception))
        server.body = json.dumps(self.success).encode()
        server.content_type = "text/html"
        with self.assertRaisesRegex(ProviderError, "^invalid_response$"):
            self.create()

    def test_incomplete_or_ambiguous_results_never_confirm_creation(self):
        server = self.start_server()
        original = server.body
        server.body = b'{"success":false,' + original[1:]
        with self.assertRaisesRegex(ProviderError, "^invalid_response$"):
            self.create()
        server.body = original
        server.extra_length = 10
        with self.assertRaisesRegex(ProviderError, "^invalid_response$"):
            self.create()

    def test_transport_errors_hide_secrets_and_do_not_retry(self):
        for error, code in ((TimeoutError, "timeout"), (OSError, "transport_error")):
            with patch(CONNECTION, side_effect=error(self.key + self.password)) as connect, patch(CREATE_PATH, TEST_PATH):
                with self.assertRaisesRegex(ProviderError, f"^{code}$"):
                    self.create()
                connect.assert_called_once()

    @patch.dict(os.environ, STEAM_WEB_API_KEY="TestKeyOnly")
    def test_resolve_existing_steam_profile(self):
        server = self.start_server("api.steampowered.com")
        server.status = 200
        server.body = b'{"response":{"success":1,"steamid":"76561198123456789"}}'
        self.assertEqual(resolve_steam_id("example_name"), "76561198123456789")
        self.assertEqual(server.received, [
            ("/ISteamUser/ResolveVanityURL/v1/?vanityurl=example_name&url_type=1", "TestKeyOnly")
        ])

    @patch.dict(os.environ, STEAM_WEB_API_KEY="TestKeyOnly")
    def test_steam_rejects_missing_or_unconfirmed_ids(self):
        server = self.start_server("api.steampowered.com")
        server.status = 200
        for data in ({"success": 1, "steamID": "76561198123456789"},
                     {"response": {"success": 42, "message": "No match"}},
                     {"response": {"success": True, "steamid": "76561198123456789"}},
                     {"response": {"success": 1, "steamid": "demo-invalid"}},
                     {"response": {"success": 1}}):
            server.body = json.dumps(data).encode()
            with self.assertRaises(ProviderError):
                resolve_steam_id("example_name")

    def test_steam_does_not_accept_mail_as_a_profile_name_or_key(self):
        with patch(CONNECTION) as connect:
            for key in ("", self.email):
                with patch.dict(os.environ, STEAM_WEB_API_KEY=key):
                    with self.assertRaisesRegex(ProviderError, "^invalid_configuration$"):
                        resolve_steam_id("example_name")
            with patch.dict(os.environ, STEAM_WEB_API_KEY="TestKeyOnly"):
                for value in (self.email, "", "https://example.test", "name&key=other"):
                    with self.assertRaisesRegex(ProviderError, "^invalid_profile_name$"):
                        resolve_steam_id(value)
            connect.assert_not_called()

    @patch.dict(os.environ, STEAM_WEB_API_KEY="")
    @patch("sys.stdin.isatty", return_value=True)
    def test_cancel_lookup_before_network(self, _):
        with (patch(CONNECTION) as connect, patch("builtins.print"),
              patch("builtins.input", side_effect=["", "some_name"]),
              patch("app.services.steam_registrator.getpass", return_value="") as prompt):
            steam_main()
            prompt.assert_not_called()
            steam_main()
            prompt.assert_called_once()
            connect.assert_not_called()
