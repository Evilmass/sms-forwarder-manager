"""Request/response models shared by the API routers."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, field_validator

NOTIFICATION_EVENTS = {
    "sms_received",
    "sms_sent",
    "device_error",
    "device_offline",
    "device_online",
    "scheduled_sms_failed",
}


class ScheduledSmsRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    enabled: bool = True
    device_id: str = Field(min_length=1, max_length=128)
    sim_id: int = Field(default=0, ge=0, le=1)
    receiver: str = Field(min_length=1, max_length=64)
    content: str = Field(min_length=1, max_length=4096)
    interval_days: int = Field(default=180, ge=1, le=3650)
    execution_mode: str = "backend"
    next_run_at: str | None = None
    expected_iccid: str | None = Field(default=None, min_length=1, max_length=64)
    grace_days: int = Field(default=3, ge=1, le=30)
    max_retries: int = Field(default=3, ge=0, le=10)
    retry_interval_minutes: int = Field(default=60, ge=1, le=1440)


class ScheduledSmsPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    enabled: bool | None = None
    device_id: str | None = Field(default=None, min_length=1, max_length=128)
    sim_id: int | None = Field(default=None, ge=0, le=1)
    receiver: str | None = Field(default=None, min_length=1, max_length=64)
    content: str | None = Field(default=None, min_length=1, max_length=4096)
    interval_days: int | None = Field(default=None, ge=1, le=3650)
    execution_mode: str | None = None
    next_run_at: str | None = None
    expected_iccid: str | None = Field(default=None, min_length=1, max_length=64)
    grace_days: int | None = Field(default=None, ge=1, le=30)
    max_retries: int | None = Field(default=None, ge=0, le=10)
    retry_interval_minutes: int | None = Field(default=None, ge=1, le=1440)


class ScheduledSmsResolution(BaseModel):
    outcome: Literal["sent", "not_sent"]
    note: str = Field(min_length=1, max_length=500)


class SimCardPatch(BaseModel):
    alias: str | None = Field(default=None, max_length=100)
    phone_number: str | None = Field(default=None, max_length=64)


class NotificationRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    type: str = Field(min_length=1, max_length=40)
    enabled: bool = False
    config: dict[str, Any] = Field(default_factory=dict)
    events: list[str] = Field(default_factory=lambda: sorted(NOTIFICATION_EVENTS))
    device_id: str | None = Field(default=None, max_length=128)


class NotificationPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    type: str | None = Field(default=None, min_length=1, max_length=40)
    enabled: bool | None = None
    config: dict[str, Any] | None = None
    events: list[str] | None = None
    device_id: str | None = Field(default=None, max_length=128)


class DevicePatch(BaseModel):
    alias: str | None = Field(default=None, max_length=100)


class RebootScheduleRequest(BaseModel):
    enabled: bool
    time: str = Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    weekdays: list[Annotated[int, Field(strict=True, ge=1, le=7)]] = Field(min_length=1, max_length=7)
    # Optimistic version check prevents one open editor overwriting another.
    version: int = Field(ge=0, le=9007199254740990, strict=True)

    @field_validator("weekdays")
    @classmethod
    def unique_weekdays(cls, value: list[int]) -> list[int]:
        if len(set(value)) != len(value):
            raise ValueError("weekdays must be unique")
        return sorted(value)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)


class CommandRequest(BaseModel):
    command: str = Field(min_length=1, max_length=64)
    args: dict[str, Any] = Field(default_factory=dict)


class BatchCommandRequest(BaseModel):
    device_ids: list[str] = Field(min_length=1, max_length=50)
    command: str = Field(min_length=1, max_length=64)
    args: dict[str, Any] = Field(default_factory=dict)
