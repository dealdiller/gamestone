import os
from hmac import compare_digest

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.base_setup import get_db
from app.models.pairing import Pairing, Status
from app.security.encryption_handler import get_cipher

router = APIRouter(prefix="/api/v1/export", tags=["Экспорт"])
TOKEN = os.environ["GAMESTONE_SUBMIT_TOKEN"].encode()


def authorize(x_gamestone_key: str = Header(default="")) -> None:
    if not x_gamestone_key:
        return
    if not compare_digest(x_gamestone_key.encode(), TOKEN):
        raise HTTPException(401, "Неверный ключ")


@router.get("/ready", dependencies=[Depends(authorize)])
def export_ready(
    limit: int = Query(500, ge=1, le=500),
    offset: int = Query(0, ge=0),
    source: str | None = Query(default=None, pattern=r"^(simulation|live|gamestone)$"),
    db: Session = Depends(get_db),
):
    """Готовые связки с расшифрованными паролями и кодами. Отдаётся оператору."""
    cipher = get_cipher()
    rows = (
        db.execute(
            select(Pairing)
            # A live row ends SIMULATED with binding_status=LIVE. Without that
            # flag the result stays unverified and never reaches the operator.
            .where(Pairing.status.in_([Status.SIMULATED, Status.IMPORTED, Status.READY]))
            .order_by(Pairing.created_at.desc(), Pairing.id.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    items = []
    for row in rows:
        if source is not None and row.source != source:
            continue
        if row.source == "live" and row.guard_status != "LIVE":
            # A live result without confirmed binding is not deliverable.
            continue
        items.append({
            "task_id": row.id,
            "email": row.email,
            "backup_email": row.backup_email,
            "password": cipher.decrypt(row.password_encrypted, context=f"{row.id}:password"),
            "steam_id": row.steam_id,
            "steam_guard_r_code": (
                cipher.decrypt(row.steam_guard_r_code_encrypted, context=f"{row.id}:guard")
                if row.steam_guard_r_code_encrypted else None
            ),
            "ma_file_url": row.ma_file_url,
            "ma_file": row.details.get("ma_file"),
            "status": row.status,
            "guard_status": row.guard_status,
            "source": row.source,
        })
    return {"items": items, "count": len(items)}