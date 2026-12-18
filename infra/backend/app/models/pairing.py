from datetime import datetime
from enum import StrEnum
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Status(StrEnum):
    NEW = "NEW"
    EMAIL = "PENDING_EMAIL_CREATION"
    STEAM = "PENDING_STEAM_CREATION"
    GUARD = "PENDING_2FA_BINDING"
    CAPTCHA = "WAITING_CAPTCHA"
    SIMULATED = "SIMULATED"
    IMPORTED = "IMPORTED"
    LIVE = "LIVE"
    # Readable for existing records. The demo never emits READY.
    READY = "READY"
    FAILED_QUEUE = "FAILED_QUEUE"
    FAILED_EMAIL = "FAILED_EMAIL_CREATION"
    FAILED_STEAM = "FAILED_STEAM_CREATION"
    FAILED_GUARD = "FAILED_2FA_BINDING"


class Pairing(Base):
    __tablename__ = "pairing"
    __table_args__ = (Index("ix_pairing_created", "created_at", "id"),)

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    status: Mapped[str] = mapped_column(String(48), server_default=Status.NEW)
    attempt: Mapped[int] = mapped_column(server_default="1")
    email: Mapped[str] = mapped_column(String(254))
    password_encrypted: Mapped[str] = mapped_column(Text)
    backup_email: Mapped[str | None] = mapped_column(String(254))
    steam_id: Mapped[str | None] = mapped_column(String(64))
    steam_guard_r_code_encrypted: Mapped[str | None] = mapped_column(Text)
    ma_file_url: Mapped[str | None] = mapped_column(Text)
    # DeclarativeBase reserves the Python attribute "metadata".
    details: Mapped[dict] = mapped_column("metadata", JSONB, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    events: Mapped[list["PairingEvent"]] = relationship(
        cascade="all, delete-orphan", order_by="PairingEvent.id", passive_deletes=True
    )

    def record(self, status: Status, *, reason: str | None = None) -> None:
        self.status = status
        self.events.append(PairingEvent(status=status, attempt=self.attempt, reason=reason))

    @property
    def source(self) -> str | None:
        return self.details.get("source")

    @property
    def guard_status(self) -> str:
        # A legacy Gamestone import can have binding_status=READY. That is
        # the sender's task status, never evidence of an authenticator.
        if self.source == "live" and self.details.get("binding_status") == "LIVE":
            return "LIVE"
        if (self.source == "simulation" and self.status in (Status.SIMULATED, Status.READY)
                and self.details.get("binding_status") == "SIMULATED"):
            return "SIMULATED"
        return "UNVERIFIED"

    @property
    def can_retry(self) -> bool:
        return self.status.startswith("FAILED_") and self.source in ("simulation", "live")

    @property
    def captcha(self) -> dict:
        value = self.details.get("captcha")
        return value if isinstance(value, dict) else {}

    def __repr__(self) -> str:
        return f"<Pairing id={self.id} status={self.status}>"


class PairingEvent(Base):
    __tablename__ = "pairing_event"
    __table_args__ = (Index("ix_pairing_event_history", "pairing_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    pairing_id: Mapped[str] = mapped_column(ForeignKey("pairing.id", ondelete="CASCADE"))
    attempt: Mapped[int]
    status: Mapped[str] = mapped_column(String(48))
    reason: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
