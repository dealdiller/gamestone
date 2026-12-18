import os

from celery import Celery
from celery.signals import worker_ready
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.db.base_setup import SessionLocal
from app.models.pairing import Pairing, Status
from app.security.encryption_handler import get_cipher
from app.services.workflow_orchestrator import WorkflowOrchestrator

TASK_NAME = "workflow_orchestrator.run_full_cycle"
BROKER = f"redis://{os.environ['REDIS_HOST']}:{int(os.environ['REDIS_PORT'])}/0"
celery_app = Celery("gamestone", broker=BROKER)
celery_app.conf.update(
    task_default_queue="gamestone",
    broker_transport_options={"visibility_timeout": 60, "socket_connect_timeout": 2, "socket_timeout": 3},
    worker_prefetch_multiplier=1,
    task_ignore_result=True,
    task_serializer="json",
    accept_content=["json"],
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_publish_retry=False,
    broker_connection_retry_on_startup=True,
    worker_hijack_root_logger=False,
)


def publish(pairing_id: str, attempt: int) -> None:
    celery_app.send_task(TASK_NAME, args=[pairing_id], headers={"attempt": attempt}, ignore_result=True)


@celery_app.task(bind=True, name=TASK_NAME, autoretry_for=(OperationalError,), retry_backoff=True, max_retries=4)
def run_full_cycle(task, pairing_id: str) -> None:
    attempt = (task.request.headers or {}).get("attempt", 1)
    with SessionLocal() as db:
        WorkflowOrchestrator(db, get_cipher()).run_full_cycle(pairing_id, attempt)


@worker_ready.connect
def recover_interrupted_tasks(**kwargs):
    # Also recovers a commit followed by a crash before broker publication.
    # WAITING_CAPTCHA is deliberately excluded: the operator restarts it.
    with SessionLocal() as db:
        pending = db.execute(
            select(Pairing.id, Pairing.attempt).where(
                Pairing.details["source"].astext == "simulation",
                Pairing.status.in_([Status.NEW, Status.EMAIL, Status.STEAM, Status.GUARD])
            )
        ).all()
    for pairing_id, attempt in pending:
        publish(pairing_id, attempt)
