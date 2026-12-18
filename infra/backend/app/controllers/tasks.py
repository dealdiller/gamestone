from secrets import token_urlsafe
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from kombu.exceptions import OperationalError as BrokerError
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.celery_app import publish
from app.db.base_setup import get_db
from app.models.pairing import Pairing, Status
from app.schemas import NewTask, TaskCreated, TaskStatus, TaskView
from app.security.encryption_handler import get_cipher

router = APIRouter(prefix="/api/v1/tasks", tags=["Задачи"])


def dispatch(db: Session, item: Pairing) -> TaskCreated:
    # The committed row must be visible before the worker receives its ID.
    task_id, attempt = item.id, item.attempt
    try:
        publish(task_id, attempt)
    except (BrokerError, RedisError, OSError):
        with db.begin():
            current = db.get(Pairing, task_id, with_for_update=True, populate_existing=True)
            if current and current.status == Status.NEW and current.attempt == attempt:
                current.record(Status.FAILED_QUEUE, reason="broker")
        raise HTTPException(503, {"task_id": task_id, "message": "Задача сохранена, очередь недоступна"}) from None
    return TaskCreated(task_id=task_id, message="Задача создана и поставлена в очередь.")


@router.post("/new", status_code=202)
def create_new_task(data: NewTask, db: Session = Depends(get_db)) -> TaskCreated:
    """Учебные адреса вида atlas@example.test. Без пароля создаётся случайный тестовый секрет."""
    task_id = str(uuid4())
    password = data.password.get_secret_value() if data.password else token_urlsafe(24)
    item = Pairing(
        id=task_id, email=data.email, backup_email=data.backup_email, attempt=1,
        password_encrypted=get_cipher().encrypt(password, context=f"{task_id}:password"),
        details={"source": "simulation", "fail_once": data.simulate_failure},
    )
    with db.begin():
        item.record(Status.NEW)
        db.add(item)
    return dispatch(db, item)


@router.get("")
def list_tasks(limit: int = Query(200, ge=1, le=500), offset: int = Query(0, ge=0),
               db: Session = Depends(get_db)) -> list[TaskView]:
    columns = (
        Pairing.id, Pairing.email, Pairing.status, Pairing.attempt, Pairing.created_at, Pairing.updated_at,
        Pairing.details["source"].astext.label("source"),
    )
    rows = db.execute(select(*columns).order_by(Pairing.created_at.desc(), Pairing.id.desc()).limit(limit).offset(offset))
    return [TaskView.model_validate(row) for row in rows]


@router.get("/{task_id}/status")
def task_status(task_id: UUID, db: Session = Depends(get_db)) -> TaskStatus:
    item = db.get(Pairing, str(task_id), options=[joinedload(Pairing.events)])
    if item is None:
        raise HTTPException(404, "Задача не найдена")
    return TaskStatus.model_validate(item)


@router.post("/{task_id}/retry", status_code=202)
def retry_task(task_id: UUID, db: Session = Depends(get_db)) -> TaskCreated:
    with db.begin():
        item = db.get(Pairing, str(task_id), with_for_update=True)
        if item is None:
            raise HTTPException(404, "Задача не найдена")
        if not item.can_retry:
            raise HTTPException(409, "Повтор доступен только для завершившейся ошибкой симуляции")
        item.attempt += 1
        item.steam_id = item.steam_guard_r_code_encrypted = None
        item.record(Status.NEW)
    return dispatch(db, item)
