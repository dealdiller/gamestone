from secrets import token_urlsafe
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from kombu.exceptions import OperationalError as BrokerError
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.celery_app import publish
from app.db.base_setup import get_db
from app.models.pairing import Pairing, Status
from app.schemas import (ActivityStep, CaptchaSolution, CaptchaState, CaptchaView, LiveTask, NewTask,
                         TaskCreated, TaskStatus, TaskView)
from app.security.encryption_handler import get_cipher
from app.services.live_workflow_orchestrator import LiveWorkflowOrchestrator

router = APIRouter(prefix="/api/v1/tasks", tags=["Задачи"])


def dispatch(db: Session, item: Pairing) -> TaskCreated:
    # The committed row must be visible before the worker receives its ID.
    task_id, attempt = item.id, item.attempt
    try:
        publish(task_id, attempt)
    except (BrokerError, RedisError, OSError):
        mark_queue_failed(db, task_id, attempt)
        raise HTTPException(503, {"task_id": task_id, "message": "Задача сохранена, очередь недоступна"}) from None
    source = "live" if item.source == "live" else "simulation"
    return TaskCreated(task_id=task_id, message="Задача создана и поставлена в очередь.", source=source)


def mark_queue_failed(db: Session, task_id: str, attempt: int) -> None:
    # A caller may already hold a transaction (e.g. after db.get). Join it
    # instead of starting a second one; the caller commits everything.
    if db.in_transaction():
        current = db.get(Pairing, task_id, with_for_update=True, populate_existing=True)
        if current and current.status == Status.NEW and current.attempt == attempt:
            current.record(Status.FAILED_QUEUE, reason="broker")
    else:
        with db.begin():
            current = db.get(Pairing, task_id, with_for_update=True, populate_existing=True)
            if current and current.status == Status.NEW and current.attempt == attempt:
                current.record(Status.FAILED_QUEUE, reason="broker")


@router.post("/new", status_code=202)
def create_new_task(data: NewTask, db: Session = Depends(get_db)) -> TaskCreated:
    """Учебные адреса вида atlas1@example.test. mode=live запускает реальную регистрацию."""
    base_email = data.email.split("@")[0]
    domain = data.email.split("@")[1]
    live = data.mode == "live"
    created: list[Pairing] = []
    with db.begin():
        for i in range(data.count):
            email = f"{base_email}{i + 1}@{domain}"
            task_id = str(uuid4())
            password = data.password.get_secret_value() if data.password else token_urlsafe(24)
            item = Pairing(
                id=task_id, email=email, backup_email=data.backup_email, attempt=1,
                password_encrypted=get_cipher().encrypt(password, context=f"{task_id}:password"),
                details={"source": "live" if live else "simulation", "fail_once": data.simulate_failure},
            )
            item.record(Status.NEW)
            db.add(item)
            created.append(item)
    for item in created:
        current = db.get(Pairing, item.id, with_for_update=True, populate_existing=True)
        dispatch(db, current)
    return TaskCreated(task_id=created[0].id, message=f"Создано {data.count} задач",
                       source="live" if live else "simulation")


def require_external_mode() -> None:
    # Reject before inserting a row or mutating an attempt the worker will ignore.
    if not LiveWorkflowOrchestrator.enabled():
        raise HTTPException(503, "Внешний режим отключён. Задача не поставлена в очередь.")


@router.post("/live", status_code=202)
def create_live_task(data: LiveTask, db: Session = Depends(get_db)) -> TaskCreated:
    """При отключённом внешнем режиме запрос отклоняется до записи в базу."""
    require_external_mode()
    task_id = str(uuid4())
    password = data.password.get_secret_value() if data.password else token_urlsafe(24)
    item = Pairing(
        id=task_id, email=data.email, backup_email=data.backup_email, attempt=1,
        password_encrypted=get_cipher().encrypt(password, context=f"{task_id}:password"),
        details={"source": "live"},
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


def _activity(item: Pairing) -> list[ActivityStep]:
    """Визуальный ход живой регистрации: что подставляется и откуда.

    Пароли и коды не показываются — только имена, адреса и источники.
    """
    if item.source != "live":
        return []
    steps: list[ActivityStep] = []
    captcha = item.captcha
    events = {e.status for e in item.events}

    email_phase = "Почта создана" if Status.STEAM in events or Status.GUARD in events else "Создание почты"
    email_detail = f"Ящик {item.email} зарегистрирован на signup.live.com"
    if captcha.get("email"):
        email_detail = f"Ящик {captcha['email']} создаётся через Microsoft signup"
    steps.append(ActivityStep(step="email", phase=email_phase, detail=email_detail,
                              status="done" if email_phase == "Почта создана" else "running"))

    if captcha:
        cap_status = captcha.get("status", "WAITING")
        steps.append(ActivityStep(
            step="captcha",
            phase="Капча Microsoft" if cap_status != "SUBMITTED" else "Проверяем решение капчи",
            detail="Символы читаются с картинки и подставляются в форму CreateAccount",
            status={"WAITING": "waiting", "SUBMITTED": "running", "SOLVED": "done"}[cap_status],
        ))

    steam_name = (item.details.get("steam_account") or {}).get("name", "")
    if Status.STEAM in events:
        steps.append(ActivityStep(
            step="steam",
            phase="Аккаунт Steam создан" if Status.GUARD in events else "Создание аккаунта Steam",
            detail=f"Логин {steam_name or item.email.split('@')[0]} подставляется в форму steamcommunity.com",
            status="done" if Status.GUARD in events else "running",
        ))

    if Status.GUARD in events or Status.SIMULATED in events:
        code_source = "из письма Steam на " + item.email if item.source == "live" else "генерируется локально"
        steps.append(ActivityStep(
            step="guard",
            phase="Steam Guard привязан" if item.details.get("binding_status") == "LIVE" else "Привязка Steam Guard",
            detail=f"Код подтверждения {code_source}",
            status="done" if item.details.get("binding_status") == "LIVE" else "running",
        ))
    return steps


@router.get("/{task_id}/status")
def task_status(task_id: UUID, db: Session = Depends(get_db)) -> TaskStatus:
    item = db.get(Pairing, str(task_id), options=[joinedload(Pairing.events)])
    if item is None:
        raise HTTPException(404, "Задача не найдена")
    captcha = item.captcha if item.status == Status.CAPTCHA else {}
    return TaskStatus.model_validate({
        "id": item.id, "email": item.email, "status": item.status, "attempt": item.attempt,
        "created_at": item.created_at, "updated_at": item.updated_at, "source": item.source,
        "guard_status": item.guard_status, "events": item.events, "can_retry": item.can_retry,
        "captcha": {"status": captcha.get("status", "WAITING"), "image": captcha.get("image", "")}
                   if captcha else None,
        "activity": _activity(item),
    })


@router.get("/{task_id}/captcha-image")
def captcha_image(task_id: UUID, db: Session = Depends(get_db)):
    """Serve the operator-facing captcha image. Path comes from the DB row only."""
    item = db.get(Pairing, str(task_id))
    if item is None:
        raise HTTPException(404, "Задача не найдена")
    if item.status != Status.CAPTCHA:
        raise HTTPException(409, "Задача не ждёт капчу")
    path = item.captcha.get("image")
    if not (isinstance(path, str) and path.startswith("/tmp/gamestone-captcha/")):
        raise HTTPException(404, "Картинка недоступна")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/{task_id}/captcha", status_code=200)
def submit_captcha(task_id: UUID, data: CaptchaSolution, db: Session = Depends(get_db)) -> CaptchaState:
    """Operator reads the Microsoft captcha image and submits the characters."""
    with db.begin():
        item = db.get(Pairing, str(task_id), with_for_update=True)
        if item is None:
            raise HTTPException(404, "Задача не найдена")
        if item.status != Status.CAPTCHA:
            raise HTTPException(409, "Задача не ждёт капчу")
        if item.source != "live":
            raise HTTPException(409, "Капча доступна только для внешних задач")
        captcha = item.captcha
        if captcha.get("status") == "SUBMITTED":
            # Already dispatched; a second submission must not restart the step.
            return CaptchaState(accepted=True, refreshed=False)
        item.details = {**item.details, "captcha": {**captcha, "status": "SUBMITTED", "solution": data.solution.upper()}}
    publish(item.id, item.attempt)
    return CaptchaState(accepted=True, refreshed=False)


@router.post("/{task_id}/retry", status_code=202)
def retry_task(task_id: UUID, db: Session = Depends(get_db)) -> TaskCreated:
    with db.begin():
        item = db.get(Pairing, str(task_id), with_for_update=True)
        if item is None:
            raise HTTPException(404, "Задача не найдена")
        if not item.can_retry:
            raise HTTPException(409, "Повтор доступен только для завершившейся ошибкой симуляции")
        if item.source == "live":
            require_external_mode()
        item.attempt += 1
        item.steam_id = item.steam_guard_r_code_encrypted = None
        # A retry must start from a fresh signup session, not a stale captcha.
        item.details = {key: value for key, value in item.details.items() if key != "captcha"}
        item.record(Status.NEW)
    return dispatch(db, item)
