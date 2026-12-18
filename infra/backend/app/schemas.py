from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator

from app.models.pairing import Status

DemoEmail = Annotated[str, StringConstraints(
    strip_whitespace=True, to_lower=True, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._+-]{0,62}@example\.test$"
)]
Password = Annotated[SecretStr, Field(min_length=1, max_length=1024)]


class NewTask(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: DemoEmail
    backup_email: DemoEmail | None = None
    password: Password | None = None
    simulate_failure: Literal["email", "steam", "2fa"] | None = None


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: UUID
    status: Literal["READY", "FAILED_EMAIL_CREATION", "FAILED_STEAM_CREATION", "FAILED_2FA_BINDING"]
    email: DemoEmail
    backup_email: DemoEmail | None = None
    password: Password
    steam_id: str = Field(pattern=r"^demo-[A-Za-z0-9-]{1,59}$")
    steam_guard_r_code: SecretStr = Field(min_length=6, max_length=128)
    ma_file_url: str = Field(pattern=r"^https://files\.example\.test/[A-Za-z0-9_.-]{1,128}$")

    @field_validator("steam_guard_r_code")
    @classmethod
    def check_demo_code(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith("demo-"):
            raise ValueError("Use a synthetic code")
        return value


class EventView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    status: Status
    attempt: int
    created_at: datetime
    reason: str | None


class TaskView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str
    source: Literal["simulation", "gamestone"] | None
    status: Status
    attempt: int
    created_at: datetime
    updated_at: datetime


class TaskStatus(TaskView):
    guard_status: Literal["SIMULATED", "UNVERIFIED"]
    logs: list[EventView] = Field(validation_alias="events")
    can_retry: bool


class TaskCreated(BaseModel):
    task_id: UUID
    message: str
    source: Literal["simulation"] = "simulation"
