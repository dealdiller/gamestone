import os
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import delete

from app.controllers.tasks import create_live_task, retry_task
from app.db.base_setup import SessionLocal
from app.models.pairing import Pairing, Status
from app.schemas import LiveTask
from app.security.encryption_handler import get_cipher
from app.services.live_workflow_orchestrator import LiveWorkflowOrchestrator
from app.services.outlook_registrator import OutlookRegistrator


class LiveCycleTests(unittest.TestCase):
    """Exercise the live orchestrator with loopback stubs. Never contact providers."""

    def setUp(self):
        self.cipher = get_cipher()
        self.email = f"live-{uuid4().hex[:8]}@outlook.com"
        self.backup = f"reserve-{uuid4().hex[:8]}@gmail.com"
        self.password = "Test-Pass-1234"
        self._env = patch.dict(os.environ, FIRSTMAIL_USERNAME="test-user", FIRSTMAIL_API_KEY="test-token")
        self._env.start()
        self.addCleanup(self._env.stop)

    @staticmethod
    def remove_test_row(tid):
        with SessionLocal.begin() as db:
            db.execute(delete(Pairing).where(Pairing.id == tid))

    def make_row(self, status=Status.NEW):
        tid = str(uuid4())
        with SessionLocal.begin() as db:
            row = Pairing(
                id=tid, email=self.email, backup_email=self.backup, attempt=1,
                password_encrypted=self.cipher.encrypt(self.password, context=f"{tid}:password"),
                details={"source": "live"},
            )
            row.record(Status.NEW)
            if status != Status.NEW:
                row.record(status)
            db.add(row)
        self.addCleanup(self.remove_test_row, tid)
        return tid

    def test_full_cycle_transitions(self):
        tid = self.make_row()
        with SessionLocal() as db:
            with patch("app.services.live_workflow_orchestrator.mailbox_session"), \
                    patch("app.services.steam_account_creator.LiveSession"), \
                    patch("app.services.steam_guard_creator.LiveSession"):
                flow = LiveWorkflowOrchestrator(db, self.cipher)
            with patch.object(flow, "_create_mailbox") as email_step, \
                    patch.object(flow, "_register_steam") as steam_step, \
                    patch.object(flow, "_bind_guard") as guard_step:
                email_step.side_effect = lambda item: None
                steam_step.side_effect = lambda item: None
                guard_step.side_effect = lambda item: None
                flow.run_full_cycle(tid, 1)
            row = db.get(Pairing, tid)
            self.assertEqual(row.status, Status.SIMULATED)
            self.assertEqual(row.details.get("binding_status"), "LIVE")
            self.assertEqual([e.status for e in row.events], [
                Status.NEW, Status.EMAIL, Status.STEAM, Status.GUARD, Status.SIMULATED,
            ])

    def test_failure_marks_step_and_stops(self):
        tid = self.make_row()
        with SessionLocal() as db:
            with patch("app.services.live_workflow_orchestrator.mailbox_session"), \
                    patch("app.services.steam_account_creator.LiveSession"), \
                    patch("app.services.steam_guard_creator.LiveSession"):
                flow = LiveWorkflowOrchestrator(db, self.cipher)
            with patch.object(flow, "_create_mailbox", side_effect=ValueError("boom")):
                flow.run_full_cycle(tid, 1)
            row = db.get(Pairing, tid)
            self.assertEqual(row.status, Status.FAILED_EMAIL)
            self.assertEqual(row.events[-1].reason, "live")

    def test_live_row_is_skipped_by_simulator(self):
        from app.services.workflow_orchestrator import WorkflowOrchestrator

        tid = self.make_row(Status.EMAIL)
        for enabled in (False, True):
            with self.subTest(enabled=enabled), SessionLocal() as db, \
                    patch.object(LiveWorkflowOrchestrator, "enabled", return_value=enabled), \
                    patch.object(LiveWorkflowOrchestrator, "__init__", return_value=None), \
                    patch.object(LiveWorkflowOrchestrator, "run_full_cycle"):
                WorkflowOrchestrator(db, self.cipher).run_full_cycle(tid, 1, delay=0)
                row = db.get(Pairing, tid)
                self.assertEqual(row.status, Status.EMAIL)
                self.assertEqual([e.status for e in row.events], [Status.NEW, Status.EMAIL])

    def test_disabled_external_mode_rejects_creation_before_storage(self):
        with patch.object(LiveWorkflowOrchestrator, "enabled", return_value=False), \
                patch("app.controllers.tasks.publish") as publish:
            db = MagicMock()
            with self.assertRaises(HTTPException) as raised:
                create_live_task(LiveTask(email="sample@example.test"), db)
            self.assertEqual(raised.exception.status_code, 503)
            db.begin.assert_not_called()
            db.add.assert_not_called()
            publish.assert_not_called()

    def test_disabled_external_mode_keeps_failed_attempt_intact(self):
        db = MagicMock()
        item = db.get.return_value
        item.source, item.can_retry, item.attempt = "live", True, 2
        with patch.object(LiveWorkflowOrchestrator, "enabled", return_value=False), \
                patch("app.controllers.tasks.publish") as publish:
            with self.assertRaises(HTTPException) as raised:
                retry_task(uuid4(), db)
            self.assertEqual(raised.exception.status_code, 503)
            self.assertEqual(item.attempt, 2)
            item.record.assert_not_called()
            publish.assert_not_called()

    def test_outlook_registrator_encrypts_provider_password(self):
        tid = str(uuid4())
        secret = "Provider-Password-1"
        with patch("app.services.outlook_registrator.request_json",
                   return_value={"success": True, "email": self.email, "password": secret}):
            result = OutlookRegistrator(self.cipher).register_outlook_email(
                self.email, self.backup, pairing_id=tid
            )
        self.assertEqual(result["email"], self.email)
        self.assertEqual(self.cipher.decrypt(result["encrypted_password"], context=f"{tid}:password"), secret)


if __name__ == "__main__":
    unittest.main()