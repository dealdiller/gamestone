import logging
import time

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.pairing import Pairing, Status
from app.security.encryption_handler import EncryptionHandler
from app.services.outlook_registrator import OutlookRegistrator
from app.services.steam_registrator import SteamRegistrator
from app.services.twofa_creator import TwoFACreator

logger = logging.getLogger(__name__)


class WorkflowOrchestrator:
    def __init__(self, db: Session, cipher: EncryptionHandler):
        self.db = db
        self.steps = {
            Status.EMAIL: ("email", OutlookRegistrator(cipher).register_outlook_email, Status.STEAM, Status.FAILED_EMAIL),
            Status.STEAM: ("steam", SteamRegistrator(cipher).register_steam_account, Status.GUARD, Status.FAILED_STEAM),
            Status.GUARD: ("2fa", TwoFACreator(cipher).bind_steam_guard, Status.READY, Status.FAILED_GUARD),
        }

    def run_full_cycle(self, pairing_id: str, attempt: int, *, delay: float = 2) -> None:
        # Each transition and its event are atomic. A redelivery can resume a
        # pending step. An old message cannot advance a newer attempt.
        while True:
            with self.db.begin():
                item = self.db.get(Pairing, pairing_id, with_for_update=True, populate_existing=True)
                if item is None or item.attempt != attempt or item.details.get("source") != "simulation":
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
                            action(item)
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
                    if next_status == Status.READY:
                        return
                else:
                    return
            # Simulate latency outside the transaction.
            time.sleep(delay)
