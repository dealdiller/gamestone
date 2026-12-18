import logging
import time

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.pairing import Pairing, Status
from app.security.encryption_handler import EncryptionHandler
from app.services.live_workflow_orchestrator import LiveWorkflowOrchestrator
from app.services.outlook_registrator import SimulatedOutlookRegistrator
from app.services.steam_registrator import SimulatedSteamRegistrator
from app.services.twofa_creator import SimulatedTwoFACreator

logger = logging.getLogger(__name__)


class UnconfirmedBinding(Exception):
    pass


class WorkflowOrchestrator:
    def __init__(self, db: Session, cipher: EncryptionHandler):
        self.db = db
        self.cipher = cipher
        self.steps = {
            Status.EMAIL: (
                "email", SimulatedOutlookRegistrator(cipher).register_outlook_email, Status.STEAM, Status.FAILED_EMAIL
            ),
            Status.STEAM: (
                "steam", SimulatedSteamRegistrator(cipher).register_steam_account, Status.GUARD, Status.FAILED_STEAM
            ),
            Status.GUARD: (
                "2fa", SimulatedTwoFACreator(cipher).bind_steam_guard, Status.SIMULATED, Status.FAILED_GUARD
            ),
        }

    def run_full_cycle(self, pairing_id: str, attempt: int, *, delay: float = 2) -> None:
        # Each transition and its event are atomic. A redelivery can resume a
        # pending step. An old message cannot advance a newer attempt.
        if LiveWorkflowOrchestrator.enabled():
            # A live row only runs the real cycle. A simulation row only runs
            # the local simulator. The source decides, not the flag.
            with self.db.begin():
                probe = self.db.get(Pairing, pairing_id)
            if probe is not None and probe.source == "live":
                LiveWorkflowOrchestrator(self.db, self.cipher).run_full_cycle(pairing_id, attempt)
            elif probe is None or probe.source == "simulation":
                self._run_simulation(pairing_id, attempt, delay=delay)
            return
        self._run_simulation(pairing_id, attempt, delay=delay)

    def _run_simulation(self, pairing_id: str, attempt: int, *, delay: float = 2) -> None:
        while True:
            with self.db.begin():
                item = self.db.get(Pairing, pairing_id, with_for_update=True, populate_existing=True)
                if item is None or item.attempt != attempt or item.source != "simulation":
                    return
                if item.status == Status.NEW:
                    item.record(Status.EMAIL)
                elif item.status in self.steps:
                    phase, action, next_status, failed_status = self.steps[item.status]
                    if item.attempt == 1 and item.details.get("fail_once") == phase:
                        item.record(failed_status, reason="simulation")
                        return
                    try:
                        # Discard partial writes if a step fails.
                        with self.db.begin_nested():
                            result = action(item)
                            if next_status == Status.SIMULATED:
                                if result is not Status.SIMULATED:
                                    raise UnconfirmedBinding
                                item.details = {**item.details, "binding_status": Status.SIMULATED.value}
                    except UnconfirmedBinding:
                        item.record(Status.FAILED_GUARD, reason="unconfirmed")
                        return
                    except (ValueError, TypeError):
                        item.record(failed_status, reason="invalid_data")
                        return
                    except SQLAlchemyError:
                        # The Celery task retries transient connection failures.
                        raise
                    except Exception as exc:
                        # A service error may contain a secret. Keep only the exception type.
                        logger.error("Task %s, step %s: %s", pairing_id, phase, type(exc).__name__)
                        item.record(failed_status, reason="service_error")
                        return
                    item.record(next_status)
                    if next_status == Status.SIMULATED:
                        return
                else:
                    return
            # Simulate latency outside the transaction.
            time.sleep(delay)
