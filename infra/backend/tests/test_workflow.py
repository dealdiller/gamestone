import json
import os
import time
import unittest
from secrets import token_hex
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import delete, select

from app.controllers.tasks import create_new_task
import app.controllers.tasks as app_tasks
from app.db.base_setup import SessionLocal
from app.models.pairing import Pairing, Status
from app.schemas import NewTask
from app.security.encryption_handler import get_cipher
from app.services.twofa_creator import SimulatedTwoFACreator
from app.services.workflow_orchestrator import WorkflowOrchestrator

TASKS = "/api/v1/tasks"
SUBMIT = "/api/gamestone/submit/"


class WorkflowTests(unittest.TestCase):
    """Run only inside the local API container. Each case owns a unique test mailbox."""

    def setUp(self):
        self.email = f"qa-{uuid4().hex}@example.test"
        self.secret = "Пример-" + token_hex(18) + "\0"
        self.guard = "demo-" + token_hex(12)
        self.cipher = get_cipher()

    def tearDown(self):
        with SessionLocal.begin() as db:
            db.execute(delete(Pairing).where(Pairing.email.like(self.email + "%")))

    def created_email(self, index: int = 1) -> str:
        """Адрес задачи, который сервер сохраняет: имя получает нумерацию."""
        base = self.email.split("@")[0]
        return f"{base}{index}@{self.email.split('@')[1]}"

    def request(self, path, payload=None, *, expected=200, authorized=False):
        headers = {"Content-Type": "application/json"}
        if authorized:
            headers["X-Gamestone-Key"] = os.environ["GAMESTONE_SUBMIT_TOKEN"]
        data = None if payload is None else json.dumps(payload).encode()
        try:
            response = urlopen(Request("http://127.0.0.1:8000" + path, data, headers), timeout=12)
        except HTTPError as exc:
            response = exc
        with response:
            self.assertEqual(expected, response.status, path)
            raw = response.read().decode()
        self.assertNotIn(self.secret[7:24], raw)
        self.assertNotIn(self.guard, raw)
        self.assertNotIn("password_encrypted", raw)
        self.assertNotIn("steam_guard_r_code_encrypted", raw)
        return json.loads(raw)

    def wait_for(self, task_id, expected):
        until = time.monotonic() + 60
        while time.monotonic() < until:
            current = self.request(f"{TASKS}/{task_id}/status")
            if current["status"] in ("SIMULATED", "IMPORTED", "READY") or current["status"].startswith("FAILED_"):
                self.assertEqual(current["status"], expected)
                return current
            time.sleep(0.5)
        self.fail("Worker did not finish within 60 seconds")

    def test_worker_and_retry(self):
        result = self.request(TASKS + "/new", {
            "email": self.email, "password": self.secret, "simulate_failure": "steam"
        }, expected=202)
        self.assertEqual(result["source"], "simulation")
        tid = result["task_id"]
        failed = self.wait_for(tid, "FAILED_STEAM_CREATION")
        self.assertEqual(failed["guard_status"], "UNVERIFIED")
        self.assertTrue(failed["can_retry"])
        self.assertEqual([e["status"] for e in failed["logs"]], [
            "NEW", "PENDING_EMAIL_CREATION", "PENDING_STEAM_CREATION", "FAILED_STEAM_CREATION"
        ])
        path = f"{TASKS}/{tid}/retry"
        self.request(path, {}, expected=202)
        self.request(path, {}, expected=409)
        success = self.wait_for(tid, "SIMULATED")
        self.assertEqual(success["source"], "simulation")
        self.assertEqual(success["guard_status"], "SIMULATED")
        self.assertEqual(success["attempt"], 2)
        self.assertFalse(success["can_retry"])
        self.assertEqual([e["status"] for e in success["logs"]][4:], [
            "NEW", "PENDING_EMAIL_CREATION", "PENDING_STEAM_CREATION", "PENDING_2FA_BINDING", "SIMULATED"
        ])
        self.request(path, {}, expected=409)
        with SessionLocal() as db:
            # Replaying either delivery must not append events or rotate secrets.
            flow = WorkflowOrchestrator(db, self.cipher)
            flow.run_full_cycle(tid, 1, delay=0)
            flow.run_full_cycle(tid, 2, delay=0)
            row = db.get(Pairing, tid)
            self.assertEqual(len(row.events), 9)
            self.assertEqual(row.details["binding_status"], "SIMULATED")
            self.assertEqual(self.cipher.decrypt(row.password_encrypted, context=tid + ":password"), self.secret)
            self.assertTrue(self.cipher.decrypt(row.steam_guard_r_code_encrypted, context=tid + ":guard").startswith("demo-"))
        tasks = self.request(TASKS)
        self.assertEqual(next(t for t in tasks if t["id"] == tid)["source"], "simulation")

    def test_ingestion(self):
        tid = str(uuid4())
        payload = {
            "task_id": tid, "status": "READY", "email": self.email,
            "password": self.secret, "steam_id": "demo-123",
            "steam_guard_r_code": self.guard, "ma_file_url": "https://files.example.test/mock"
        }
        self.request(SUBMIT, payload, expected=401)
        for invalid in ({"ma_file_url": "file:///tmp/not-a-link"}, {"steam_guard_r_code": "invalid"},
                        {"status": "NEW"}, {"password": ""}, {"email": "no-address"}):
            self.request(SUBMIT, {**payload, **invalid}, authorized=True, expected=422)
        received = self.request(SUBMIT, payload, expected=201, authorized=True)
        self.assertEqual(received["task_id"], tid)
        self.assertEqual(received["guard_status"], "UNVERIFIED")
        self.assertEqual(received["reported_status"], "READY")
        self.assertEqual(received["final_status"], "IMPORTED")
        self.request("/gamestone/submit/", payload, expected=409, authorized=True)
        current = self.request(f"{TASKS}/{tid}/status")
        self.assertEqual(current["source"], "gamestone")
        self.assertEqual(current["status"], "IMPORTED")
        self.assertEqual(current["logs"][0]["status"], "IMPORTED")
        self.assertEqual(current["guard_status"], "UNVERIFIED")
        self.assertEqual(current["logs"][0]["reason"], "imported")
        self.assertFalse(current["can_retry"])
        with SessionLocal() as db:
            row = db.get(Pairing, tid)
            self.assertEqual(row.details["binding_status"], "UNVERIFIED")
            self.assertNotEqual(row.password_encrypted, self.secret)
            self.assertNotEqual(row.steam_guard_r_code_encrypted, self.guard)
            self.assertEqual(self.cipher.decrypt(row.password_encrypted, context=tid + ":password"), self.secret)
            self.assertEqual(self.cipher.decrypt(row.steam_guard_r_code_encrypted, context=tid + ":guard"), self.guard)

    def test_guard_never_treats_an_import_or_random_value_as_a_binding(self):
        tid = str(uuid4())
        item = Pairing(
            id=tid, email=self.email, status=Status.READY, steam_id=f"demo-{tid}",
            details={"source": "gamestone", "binding_status": "READY"},
            steam_guard_r_code_encrypted=self.cipher.encrypt("demo-" + token_hex(8), context=tid + ":guard"),
        )
        guard = SimulatedTwoFACreator(self.cipher)
        with self.assertRaises(ValueError):
            guard.bind_steam_guard(item)
        self.assertEqual(item.guard_status, "UNVERIFIED")
        item.details = {"source": "simulation"}
        for code in (token_hex(4), "demo-unexpected"):
            item.steam_guard_r_code_encrypted = self.cipher.encrypt(code, context=tid + ":guard")
            with self.assertRaises(ValueError):
                guard.bind_steam_guard(item)
            self.assertEqual(item.guard_status, "UNVERIFIED")

    def test_demo_cannot_call_providers_even_when_keys_are_set(self):
        tid = str(uuid4())
        with SessionLocal() as db:
            with db.begin():
                row = Pairing(
                    id=tid, email=self.email, attempt=1, details={"source": "simulation"},
                    password_encrypted=self.cipher.encrypt(self.secret, context=tid + ":password"),
                )
                row.record(Status.NEW)
                db.add(row)
            with patch.dict(os.environ, FIRSTMAIL_API_KEY="test", STEAM_WEB_API_KEY="test",
                            FIRSTMAIL_USERNAME="test-user"), \
                    patch("app.services.provider_http.HTTPSConnection") as connect:
                WorkflowOrchestrator(db, self.cipher).run_full_cycle(tid, 1, delay=0)
                connect.assert_not_called()
            self.assertEqual(row.status, Status.SIMULATED)
            self.assertEqual(row.guard_status, "SIMULATED")

    def test_missing_or_unrelated_guard_result_fails_and_rolls_back(self):
        for result in (False, None, {"success": 0}, {"success": 1}, Status.READY):
            with self.subTest(result=result), SessionLocal() as db:
                tid = str(uuid4())
                with db.begin():
                    row = Pairing(
                        id=tid, email=self.email, attempt=1, details={"source": "simulation"},
                        password_encrypted=self.cipher.encrypt(self.secret, context=tid + ":password"),
                    )
                    row.record(Status.GUARD)
                    db.add(row)

                def unconfirmed(item):
                    item.details = {**item.details, "binding_status": "SUCCESS"}
                    return result

                with patch("app.services.twofa_creator.SimulatedTwoFACreator.bind_steam_guard",
                           side_effect=unconfirmed):
                    WorkflowOrchestrator(db, self.cipher).run_full_cycle(tid, 1, delay=0)
                db.refresh(row)
                self.assertEqual(row.status, Status.FAILED_GUARD)
                self.assertEqual(row.guard_status, "UNVERIFIED")
                self.assertNotIn("binding_status", row.details)
                self.assertEqual(row.events[-1].reason, "unconfirmed")

    def test_queue_failure_is_visible_and_no_secret_in_message(self):
        with SessionLocal() as db, patch("app.controllers.tasks.publish", side_effect=OSError) as publish:
            with self.assertRaises(HTTPException) as exc:
                create_new_task(NewTask(email=self.email, password=self.secret), db)
            self.assertEqual(exc.exception.status_code, 503)
            row = db.scalar(select(Pairing).where(Pairing.email == self.created_email()))
            self.assertEqual(row.status, Status.FAILED_QUEUE)
            self.assertTrue(row.can_retry)
            publish.assert_called_once_with(row.id, 1)

    def test_missing_and_invalid_data(self):
        self.request(f"{TASKS}/{uuid4()}/status", expected=404)
        self.request(TASKS + "/not-a-uuid/status", expected=422)
        for email in ("invalid", "example@example.org", "bad name@example.test"):
            self.request(TASKS + "/new", {"email": email, "password": self.secret}, expected=422)
        for extra in ({"source": "gamestone"}, {"guard_status": "VERIFIED"}):
            self.request(TASKS + "/new", {"email": self.email, **extra}, expected=422)

    def test_live_mode_creates_live_row(self):
        with SessionLocal() as db:
            result = create_new_task(
                NewTask(email=self.email, password=self.secret, mode="live"), db)
            self.assertEqual(result.source, "live")
            row = db.scalar(select(Pairing).where(Pairing.email == self.created_email()))
            self.assertEqual(row.details.get("source"), "live")

    def test_activity_shows_visual_steps_for_live(self):
        tid = str(uuid4())
        with SessionLocal.begin() as db:
            row = Pairing(
                id=tid, email="vis@example.test", attempt=1,
                password_encrypted=self.cipher.encrypt(self.secret, context=tid + ":password"),
                details={"source": "live", "captcha": {"email": "vis@example.test", "status": "SUBMITTED"}},
            )
            row.record(Status.NEW)
            row.record(Status.EMAIL)
            row.record(Status.CAPTCHA)
            db.add(row)
        with SessionLocal() as db:
            item = db.get(Pairing, tid)
            steps = app_tasks._activity(item)
            self.assertEqual([s.step for s in steps], ["email", "captcha"])
            self.assertEqual(steps[1].status, "running")
        with SessionLocal.begin() as db:
            db.execute(delete(Pairing).where(Pairing.id == tid))

    def test_stale_delivery_and_service_error(self):
        tid = str(uuid4())
        with SessionLocal() as db:
            with db.begin():
                row = Pairing(
                    id=tid, email=self.email, attempt=2, details={"source": "simulation"},
                    password_encrypted=self.cipher.encrypt(self.secret, context=tid + ":password"),
                )
                row.record(Status.NEW)
                db.add(row)
            worker = WorkflowOrchestrator(db, self.cipher)
            worker.run_full_cycle(tid, 1, delay=0)
            self.assertEqual(row.status, Status.NEW)

            def fail_after_partial_write(pairing):
                pairing.steam_id = "demo-invalid"
                raise RuntimeError(self.secret)

            with patch("app.services.steam_registrator.SimulatedSteamRegistrator.register_steam_account",
                       side_effect=fail_after_partial_write), self.assertLogs(level="ERROR") as captured:
                WorkflowOrchestrator(db, self.cipher).run_full_cycle(tid, 2, delay=0)
            self.assertNotIn(self.secret, str(captured.output))
            db.refresh(row)
            self.assertEqual(row.status, Status.FAILED_STEAM)
            self.assertIsNone(row.steam_id)
            self.assertEqual(row.events[-1].reason, "service_error")
