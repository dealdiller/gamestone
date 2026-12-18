import os
from hmac import compare_digest

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.base_setup import get_db
from app.models.pairing import Pairing, PairingEvent, Status
from app.schemas import Submission
from app.security.encryption_handler import get_cipher

router = APIRouter()
TOKEN = os.environ["GAMESTONE_SUBMIT_TOKEN"].encode()
if len(TOKEN) < 32:
    raise RuntimeError("GAMESTONE_SUBMIT_TOKEN is too short")


def authorize(x_gamestone_key: str = Header(default="")) -> None:
    if not compare_digest(x_gamestone_key.encode(), TOKEN):
        raise HTTPException(401, "Неверный ключ отправителя")


@router.post("/api/gamestone/submit/", dependencies=[Depends(authorize)], status_code=201)
@router.post("/gamestone/submit/", dependencies=[Depends(authorize)], status_code=201, include_in_schema=False)
def receive_gamestone_data(data: Submission, db: Session = Depends(get_db)):
    """Приём синтетических результатов. Ссылку на файл сервер не открывает."""
    cipher = get_cipher()
    task_id = str(data.task_id)
    status = Status.IMPORTED if data.status == Status.READY else Status(data.status)
    with db.begin():
        statement = insert(Pairing.__table__).values(
            id=task_id, status=status, email=data.email, backup_email=data.backup_email,
            password_encrypted=cipher.encrypt(data.password.get_secret_value(), context=f"{task_id}:password"),
            steam_id=data.steam_id,
            steam_guard_r_code_encrypted=cipher.encrypt(
                data.steam_guard_r_code.get_secret_value(), context=f"{task_id}:guard"
            ),
            ma_file_url=data.ma_file_url,
            metadata={"source": "gamestone", "binding_status": "UNVERIFIED", "reported_status": data.status},
        ).on_conflict_do_nothing(index_elements=["id"]).returning(Pairing.id)
        if db.scalar(statement) is None:
            raise HTTPException(409, "Задача с этим ID уже существует")
        db.add(PairingEvent(pairing_id=task_id, status=status, attempt=1, reason="imported"))
    return {
        "message": "Данные приняты и сохранены.",
        "task_id": task_id,
        "final_status": status,
        "reported_status": data.status,
        "source": "gamestone",
        "guard_status": "UNVERIFIED",
    }
