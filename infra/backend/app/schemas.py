from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator

from app.models.pairing import Status

LiveEmail = Annotated[str, StringConstraints(
    strip_whitespace=True, to_lower=True, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
)]
DemoEmail = Annotated[str, StringConstraints(
    strip_whitespace=True, to_lower=True, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._+-]{0,62}@example\.test$"
)]
Password = Annotated[SecretStr, Field(min_length=1, max_length=1024)]


class NewTask(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: DemoEmail
    backup_email: DemoEmail | None = None
    password: Password | None = None
    count: int = Field(default=1, ge=1, le=50, description="Сколько задач создать")
    simulate_failure: Literal["email", "steam", "2fa"] | None = None


class LiveTask(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: LiveEmail = Field(description="Адрес Outlook, созданный на аккаунте Firstmail")
    backup_email: LiveEmail | None = Field(default=None, description="Резервная почта для восстановления")
    password: Password | None = Field(default=None, description="Пароль Outlook. Генерируется сервер")


class CaptchaSolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    solution: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True,
                                               pattern=r"^[A-Za-z0-9]{4,12}$")] = Field(
        description="Символы с картинки капчи Microsoft")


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
    source: Literal["simulation", "live", "gamestone"] | None
    status: Status
    attempt: int
    created_at: datetime
    updated_at: datetime


class CaptchaView(BaseModel):
    status: Literal["WAITING", "SUBMITTED", "SOLVED"]
    image: str = Field(description="Путь к картинке капчи на сервере")


class TaskStatus(TaskView):
    guard_status: Literal["SIMULATED", "UNVERIFIED", "LIVE"]
    logs: list[EventView] = Field(validation_alias="events")
    can_retry: bool
    captcha: CaptchaView | None = None


class TaskCreated(BaseModel):
    task_id: UUID
    message: str
    source: Literal["simulation", "live"]


class CaptchaState(BaseModel):
    """What the operator needs: a new image, or an acknowledgement."""

    accepted: bool = Field(description="Решение принято. Задача продолжит работу.")
    refreshed: bool = Field(description="Появилась новая картинка. Решение не подошло.")
