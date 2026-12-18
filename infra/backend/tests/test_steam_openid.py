import json
import unittest
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from secrets import token_hex
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

from starlette.requests import Request

from app.controllers import steam
from app.services import steam_openid as oid

HOST = "127.0.0.1:8000"
ORIGIN = "http://" + HOST
PROFILE = "https://steamcommunity.com/openid/id/76561198123456789"
VALID = b"ns:http://specs.openid.net/auth/2.0\nis_valid:true\n"


def nonce(seconds=0):
    now = datetime.now(UTC) + timedelta(seconds=seconds)
    return now.strftime("%Y-%m-%dT%H:%M:%SZ") + token_hex(12)


def read_cookie(headers, name):
    cookie = SimpleCookie()
    for value in headers:
        cookie.load(value)
    return cookie[name]


class SteamOpenIDTests(unittest.TestCase):
    """Real local API and Redis. Never send a test assertion to Steam."""

    def setUp(self):
        self.connect = self.enterContext(patch("app.services.steam_openid.HTTPSConnection"))
        self.connection = self.connect.return_value
        self.reply = self.connection.getresponse.return_value.__enter__.return_value
        self.reply.status = 200
        self.reply.length = len(VALID)
        self.reply.read.return_value = VALID

    def api(self, method, route, *, cookie="", expected=200, origin=ORIGIN, action="steam"):
        conn = HTTPConnection("127.0.0.1", 8000, timeout=5)
        try:
            conn.request(method, steam.PREFIX + route, headers={
                "Origin": origin, "X-Gamestone-Action": action, "Cookie": cookie,
            })
            with conn.getresponse() as response:
                data = response.read()
                self.assertEqual(response.status, expected)
                self.assertEqual(response.getheader("cache-control"), "no-store")
                return response.headers, json.loads(data) if data else None
        finally:
            conn.close()

    def begin(self):
        headers, data = self.api("POST", "/login")
        cookie = read_cookie(headers.get_all("set-cookie"), steam.FLOW_COOKIE)
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"].lower(), "lax")
        self.assertEqual(cookie["path"], steam.PREFIX)
        url = urlsplit(data["url"])
        self.assertEqual(f"{url.scheme}://{url.netloc}{url.path}", oid.ENDPOINT)
        params = parse_qs(url.query, strict_parsing=True)
        self.assertEqual(params["openid.mode"], ["checkid_setup"])
        self.assertEqual(params["openid.realm"], [ORIGIN + "/"])
        self.assertEqual(params["openid.identity"], [oid.IDENTIFIER])
        return_to = params["openid.return_to"][0]
        state = parse_qs(urlsplit(return_to).query)["state"][0]
        self.assertNotIn(cookie.value, data["url"])
        self.assertEqual(state, steam._digest(cookie.value))
        self.addCleanup(steam.store.delete, "steam:flow:" + state)
        fields = {
            "state": state,
            "openid.ns": oid.NS, "openid.mode": "id_res", "openid.op_endpoint": oid.ENDPOINT,
            "openid.identity": PROFILE, "openid.claimed_id": PROFILE, "openid.return_to": return_to,
            "openid.response_nonce": nonce(), "openid.assoc_handle": "test-association",
            "openid.signed": "signed,op_endpoint,claimed_id,identity,return_to,response_nonce,assoc_handle",
            "openid.sig": "test-only+signature=",
        }
        self.addCleanup(steam.store.delete, "steam:nonce:" + steam._digest(fields["openid.response_nonce"]))
        return cookie.OutputString(attrs=[]).split(";", 1)[0], fields

    def callback(self, cookie, fields):
        # Invoke the handler in this test process so that only the verification
        # transport is mocked. The Redis flow and session are shared with the API.
        request = Request({
            "type": "http", "method": "GET", "path": steam.PREFIX + "/callback",
            "headers": [(b"host", HOST.encode()), (b"cookie", cookie.encode())],
            "query_string": urlencode(fields).encode(),
        })
        result = steam.callback(request)
        self.assertEqual(result.status_code, 303)
        return result

    def test_browser_binding_direct_verification_and_logout(self):
        cookie, fields = self.begin()
        self.assertEqual(self.callback("", fields).headers["location"], "/#steam-invalid")
        self.assertEqual(self.callback(cookie, {**fields, "state": "a" * 64}).headers["location"], "/#steam-invalid")
        duplicate = [*fields.items(), ("openid.claimed_id", PROFILE)]
        self.assertEqual(self.callback(cookie, duplicate).headers["location"], "/#steam-invalid")
        self.connect.assert_not_called()
        result = self.callback(cookie, fields)
        self.assertEqual(result.headers["location"], "/#steam-account")
        self.connect.assert_called_once_with("steamcommunity.com", timeout=10)
        method, path, body, headers = self.connection.request.call_args.args
        self.assertEqual((method, path), ("POST", "/openid/login"))
        self.assertEqual(headers["Content-Type"], "application/x-www-form-urlencoded")
        posted = parse_qs(body.decode(), strict_parsing=True)
        expected = {name: [value] for name, value in fields.items() if name.startswith("openid.")}
        self.assertEqual(posted, {**expected, "openid.mode": ["check_authentication"]})
        session = read_cookie(result.headers.getlist("set-cookie"), steam.SESSION_COOKIE)
        self.assertTrue(session["httponly"])
        self.assertEqual(int(session["max-age"]), 3600)
        self.addCleanup(steam.store.delete, "steam:session:" + steam._digest(session.value))
        token = f"{steam.SESSION_COOKIE}={session.value}"
        self.assertIsNone(self.api("GET", "/session")[1]["steam_id"])
        _, current = self.api("GET", "/session", cookie=token)
        self.assertEqual(current["steam_id"], "76561198123456789")
        self.assertEqual(current["guard_status"], "UNVERIFIED")
        self.assertIs(current["email_verified"], False)
        self.assertNotIn(session.value, json.dumps(current))
        original_key = "steam:session:" + steam._digest(session.value)
        stored = steam.store.get(original_key)
        self.assertNotIn(current["steam_id"], stored)
        copied = token_hex(22)[:43]
        copy_key = "steam:session:" + steam._digest(copied)
        self.addCleanup(steam.store.delete, copy_key)
        copied_cookie = f"{steam.SESSION_COOKIE}={copied}"
        for value in (stored, json.dumps(current)):
            steam.store.set(copy_key, value, ex=10)
            self.assertIsNone(self.api("GET", "/session", cookie=copied_cookie)[1]["steam_id"])
        self.assertEqual(self.callback(cookie, fields).headers["location"], "/#steam-invalid")
        self.assertEqual(self.connect.call_count, 1)
        other, repeated = self.begin()
        repeated["openid.response_nonce"] = fields["openid.response_nonce"]
        self.assertEqual(self.callback(other, repeated).headers["location"], "/#steam-invalid")
        self.api("POST", "/logout", cookie=token, origin="https://other.example.test", expected=403)
        self.assertEqual(self.api("GET", "/session", cookie=token)[1]["steam_id"], current["steam_id"])
        self.api("POST", "/logout", cookie=token, expected=204)
        self.assertIsNone(self.api("GET", "/session", cookie=token)[1]["steam_id"])

    def test_cancel_and_expired_or_cross_origin_flow(self):
        self.api("POST", "/login", origin="https://other.example.test", expected=403)
        self.api("POST", "/login", action="", expected=403)
        cookie, fields = self.begin()
        path = "/callback?" + urlencode({"state": fields["state"], "openid.mode": "cancel"})
        headers, _ = self.api("GET", path, cookie=cookie, expected=303)
        self.assertEqual(headers["location"], "/#steam-cancelled")
        self.assertEqual(self.callback(cookie, fields).headers["location"], "/#steam-invalid")
        expired, fields = self.begin()
        steam.store.delete("steam:flow:" + fields["state"])
        self.assertEqual(self.callback(expired, fields).headers["location"], "/#steam-invalid")
        self.connect.assert_not_called()

    def test_rejects_untrusted_or_unsigned_claims_before_sending(self):
        for change in (
            {"openid.op_endpoint": "https://other.example.test/openid/login"},
            {"openid.claimed_id": PROFILE + "0"}, {"openid.mode": "check_authentication"},
            {"openid.return_to": ORIGIN + "/elsewhere"}, {"openid.ns": "other"},
            {"openid.identity": "https://other.example.test", "openid.claimed_id": "https://other.example.test"},
            {"openid.signed": "identity,claimed_id"}, {"openid.response_nonce": nonce(-720)},
            {"openid.response_nonce": nonce(180)}, {"openid.response_nonce": "bad"},
            {"openid.sig": ""}, {"openid.key": "unknown"}, {"steam_guard_r_code": "demo-only"},
        ):
            with self.subTest(fields=list(change)):
                cookie, fields = self.begin()
                response = self.callback(cookie, {**fields, **change})
                self.assertEqual(response.headers["location"], "/#steam-invalid")
                self.assertNotIn("set-cookie", response.headers)
        self.connect.assert_not_called()

    def test_unsigned_provider_response_and_outage_never_issue_session(self):
        for body in (b"is_valid:true\n", VALID + b"is_valid:false\n",
                     VALID.replace(b"true", b"false"), VALID.replace(b"true", b"true-ish"),
                     b'{"success":1}', b"x" * 4097):
            self.reply.read.return_value = body
            self.reply.length = len(body)
            result = self.callback(*self.begin())
            self.assertEqual(result.headers["location"], "/#steam-invalid")
            self.assertNotIn("set-cookie", result.headers)
        self.reply.status = 302
        self.assertEqual(self.callback(*self.begin()).headers["location"], "/#steam-unavailable")
        self.connect.side_effect = TimeoutError
        self.assertEqual(self.callback(*self.begin()).headers["location"], "/#steam-unavailable")
