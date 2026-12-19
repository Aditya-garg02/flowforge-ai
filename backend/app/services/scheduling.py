from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import CroniterBadDateError, croniter
from pydantic import Field, field_validator, model_validator

from app.engine.contracts import Contract, Identifier
from app.engine.library.data import valid_pointer


class ScheduleOptions(Contract):
    cron: str = Field(min_length=5, max_length=100)
    timezone: str = Field(default="UTC", min_length=1, max_length=80)
    start_date: date | None = Field(default=None, strict=False)
    end_date: date | None = Field(default=None, strict=False)
    missed: Literal["coalesce", "skip", "catch_up"] = "coalesce"
    overlap: Literal["allow", "skip"] = "skip"

    @field_validator("cron")
    @classmethod
    def check_expression(cls, value):
        if len(value.split()) != 5 or not croniter.is_valid(value, strict=True):
            raise ValueError("Use a valid five-field cron expression")
        return value

    @field_validator("timezone")
    @classmethod
    def check_zone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Use an IANA time zone such as Asia/Kolkata") from exc
        return value

    @model_validator(mode="after")
    def check_window(self):
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("The end date must be on or after the start date")
        return self

    def next_after(self, current: datetime) -> datetime | None:
        zone = ZoneInfo(self.timezone)
        local = current.astimezone(zone)
        if self.start_date and local.date() < self.start_date:
            local = datetime.combine(self.start_date, time.min, zone) - timedelta(seconds=1)
        try:
            match = croniter(self.cron, local, max_years_between_matches=8).get_next(datetime)
        except CroniterBadDateError:
            return None
        if self.end_date and match.date() > self.end_date:
            return None
        return match.astimezone(UTC)

    def preview(self, current: datetime) -> list[datetime]:
        result = []
        for _ in range(5):
            current = self.next_after(current)
            if current is None:
                break
            result.append(current)
        return result


class WebhookOptions(Contract):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "POST"
    input_mapping: dict[Identifier, str] = Field(default_factory=dict, max_length=64)
    id_field: Identifier = "id"
    status_field: Identifier = "status"
    rate_limit: int = Field(default=30, ge=1, le=120)
    github_signing: Identifier | None = None

    @field_validator("input_mapping")
    @classmethod
    def check_mapping(cls, value):
        for path in value.values():
            valid_pointer(path)
        return value

    @model_validator(mode="after")
    def check_response(self):
        if self.id_field == self.status_field:
            raise ValueError("Execution ID and status require distinct response fields")
        if self.github_signing and self.method != "POST":
            raise ValueError("GitHub signature verification requires POST")
        return self
